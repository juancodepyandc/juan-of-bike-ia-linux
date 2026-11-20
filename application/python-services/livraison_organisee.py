#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""livraison_organisee — organise un run 3D en arborescence propre, lisible et sans doublon.

Arborescence livrée (chaque dossier n'est créé/conservé que s'il contient des livrables réels) :
    <run>/
      prompt/       la demande utilisateur (un seul exemplaire `prompt.txt`)
      reference/    UNIQUEMENT les références finales retenues (`face.png`, `photo_source.*`, vues retenues)
      modele/       `modele_couleurs.glb` + `modele_geometrie.glb`
      mouvement/    STRICTEMENT conditionnel : uniquement si une animation/rigging existe
      apercus/      vues finales (`vue_face.png`, `vue_droite.png`, `vue_dos.png`, `vue_gauche.png`,
                    `GEOMETRIE.png`, `planche_identite.png`, etc.), sans doublon dans `journal/verifications/`
      journal/      dossier unique fusionnant `audits/` + `journal/` (`rapport.json`, `rapport_final.json`,
                    `planche_identite.png`, etc.)
      travail/      uniquement conservé si `AURORA_KEEP_WORK=1` (ou `AURORA_GARDER_TRAVAIL=1`) ; purgé par défaut
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

_INTERMEDIAIRES_REFERENCE = (
    "*_identite_[0-9]*",
    "*_identite_solo_*",
    "*_sujet_*_accepte.png",
    "*_ancre_*",
    "*_juge_identite*",
    "*_sur_blanc.png",
    "*_photo*_rectifiee.png",
    "*_front_synth*",
    "*_front_seed*",
    "*_anat_*",
    "*anat_*",
    "cand_*",
    "*_blanc.png",
    "*_try*_reference.png",
    "*_try[0-9]*",
    "*_mvstrip*",
    "*mvstrip*",
    "*_reperage.png",
    "_essais_face3d",
    "_essais_vues",
    "_vlm_blanc",
)
_DOSSIERS_TRAVAIL_DIRECT = ("work", "_essais_face3d", "_essais_vues", "_vlm_blanc", "rescue", "*_masques")

# Convention Blender Z-up d'orient_rendu_bpy.py (glTF +Z = Blender -Y = az 270°) :
#   az 270° = face (+Z), az 000° = profil droit (+X), az 090° = dos (-Z), az 180° = profil gauche (-X)
_AZIMUT_NOMS_CLAIRS = {
    "270": "vue_face.png",
    "000": "vue_droite.png",
    "090": "vue_dos.png",
    "180": "vue_gauche.png",
}

_VUE_AZ_RE = re.compile(r"(?:^|_)vue(000|090|180|270)\.png$", re.IGNORECASE)


def _est_intermediaire_reference(chemin: Path, run_dir: Path) -> bool:
    """Vrai pour les essais intermédiaires d'identité, découpes VLM et dossiers de travail : jamais dans `reference/`."""
    try:
        parts = chemin.resolve().relative_to(run_dir.resolve()).parts
    except ValueError:
        parts = (chemin.name,)
    if any(fnmatch.fnmatch(part, motif) for part in parts for motif in _INTERMEDIAIRES_REFERENCE):
        return True
    if "work" in parts[:-1] and not (chemin.name.endswith("_reference.png") or "_reference_v" in chemin.name):
        return True
    return False


def _glb_sans_materiaux(src: str | Path, dst: str | Path) -> dict:
    """Write a complete geometry GLB atomically, discarding unreferenced image bytes."""
    try:
        import glb_io
        graph, blob = glb_io.load(src)
        for mesh in graph.get("meshes", []):
            for primitive in mesh.get("primitives", []):
                primitive["material"] = 0
                primitive.get("attributes", {}).pop("COLOR_0", None)
        for key in ("textures", "images", "samplers"):
            graph.pop(key, None)
        graph["materials"] = [
            {
                "name": "AuroraClayGeometry",
                "doubleSided": True,
                "pbrMetallicRoughness": {
                    "baseColorFactor": [0.84, 0.84, 0.84, 1.0],
                    "metallicFactor": 0.08,
                    "roughnessFactor": 0.34,
                },
            }
        ]

        if "EXT_meshopt_compression" not in graph.get("extensionsUsed", []):
            used: set[int] = set()

            def references(value: Any) -> None:
                if isinstance(value, dict):
                    for key, child in value.items():
                        if key == "bufferView":
                            used.add(child)
                        else:
                            references(child)
                elif isinstance(value, list):
                    for child in value:
                        references(child)

            references(graph)
            remap, views, compact = {}, [], bytearray()
            for index in sorted(used):
                view = dict(graph["bufferViews"][index])
                if view.get("buffer", 0) != 0:
                    raise ValueError("External geometry buffers cannot be packaged as a GLB")
                while len(compact) % 4:
                    compact.append(0)
                start = view.get("byteOffset", 0)
                view["byteOffset"] = len(compact)
                compact.extend(memoryview(blob)[start:start + view["byteLength"]])
                remap[index] = len(views)
                views.append(view)

            def reindex(value: Any) -> None:
                if isinstance(value, dict):
                    for key, child in value.items():
                        if key == "bufferView":
                            value[key] = remap[child]
                        else:
                            reindex(child)
                elif isinstance(value, list):
                    for child in value:
                        reindex(child)

            reindex(graph)
            graph["bufferViews"] = views
            graph["buffers"] = [{"byteLength": len(compact)}]
            blob = compact
        size = glb_io.save(dst, graph, blob)
        return {"ok": True, "fichier": str(dst), "size_bytes": size}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _lire_json_sur(chemin: Path) -> Any:
    if not chemin.is_file():
        return None
    try:
        return json.loads(chemin.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None


def _detecter_mouvement_reel(run_dir: Path, run_id: str, rigged_mesh: str | None) -> bool:
    """Détermine s'il existe réellement un livrable d'animation/rigging non vide."""
    if rigged_mesh and Path(rigged_mesh).is_file():
        return True
    d_mouv = run_dir / "mouvement"
    d_motion = run_dir / "motion"
    for folder in (d_mouv, d_motion):
        if not folder.is_dir():
            continue
        for item in folder.rglob("*"):
            if item.is_file() and item.suffix.lower() in (".glb", ".gltf", ".bvh", ".fbx", ".png", ".mp4", ".webp"):
                return True
    if (run_dir / f"{run_id}_MOUVEMENT_GEOMETRIE.png").is_file():
        return True
    if (run_dir / f"{run_id}_MOUVEMENT_GEOMETRIE_frames").is_dir():
        return True
    if (run_dir / f"{run_id}_COMPOSITE").is_dir():
        return True
    return False


def _score_vue_apercu(src: Path, apercus_dir: Path) -> tuple[int, float]:
    """Note une vue rendue pour sélectionner la plus finale en cas de doublon sur un même azimut."""
    nom = src.name.lower()
    score = 0
    if "_mesh_vue" in nom:
        score += 40
    elif "livrable" in nom:
        score += 30
    elif "final" in nom:
        score += 20
    if any(tok in nom for tok in ("_raw_", "_init_", "_avant_", "_before_", "_try")):
        score -= 25
    if src.parent == apercus_dir:
        score += 5
    try:
        mtime = src.stat().st_mtime
    except OSError:
        mtime = 0.0
    return (score, mtime)


def organiser(run_dir: str | Path, run_id: str, *,
              final_mesh: str | None = None,
              rigged_mesh: str | None = None,
              front_reference: str | None = None) -> dict:
    """Range le run en arborescence propre, sans doublons ni dossiers vides. Idempotent et best-effort."""
    run_dir = Path(run_dir)
    if run_dir.name in ("conversations", "3d", "output"):
        if not run_id:
            return {"ok": False, "error": "refus d'organiser le dossier parent: %s" % run_dir}
        run_dir = run_dir / run_id
    if not run_dir.is_dir():
        return {"ok": False, "error": "run_dir absent: %s" % run_dir}

    d_prompt = run_dir / "prompt"
    d_ref = run_dir / "reference"
    d_modele = run_dir / "modele"
    d_apercus = run_dir / "apercus"
    d_mouv = run_dir / "mouvement"
    d_journal = run_dir / "journal"
    d_travail = run_dir / "travail"

    # mouvement/ est STRICTEMENT conditionnel : absent pour tout modèle statique.
    avec_mouvement = _detecter_mouvement_reel(run_dir, run_id, rigged_mesh)
    dossiers = [d_prompt, d_ref, d_modele, d_apercus, d_journal, d_travail]
    if avec_mouvement:
        dossiers.append(d_mouv)
    for d in dossiers:
        d.mkdir(parents=True, exist_ok=True)

    deplaces: list[str] = []
    errors: list[str] = []

    def _mv(src: Path, dst: Path) -> Path | None:
        try:
            if src.is_file() and src.resolve() != dst.resolve():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
                deplaces.append("%s -> %s" % (src.name, dst.relative_to(run_dir)))
                return dst
        except Exception:  # noqa: BLE001
            pass
        return dst if dst.is_file() else None

    # 1) LIVRABLES 3D nommés clairement (uniquement dans modele/ et, si animé, mouvement/)
    livraison: dict = {}
    if not (final_mesh and Path(final_mesh).is_file()):
        cand_glbs = [
            c for c in run_dir.rglob("*.glb")
            if d_modele not in c.parents
            and d_mouv not in c.parents
            and "motion" not in c.relative_to(run_dir).parts
            and not c.name.endswith("_geometrie.glb")
            and "mouvement" not in c.name.lower()
        ]
        if cand_glbs:
            cand_glbs.sort(key=lambda f: (1 if f.name.endswith("_mesh.glb") else 0, f.stat().st_size), reverse=True)
            final_mesh = str(cand_glbs[0])

    if final_mesh and Path(final_mesh).is_file():
        p = _mv(Path(final_mesh), d_modele / "modele_couleurs.glb")
        if p:
            livraison["modele_couleurs"] = str(p)
            geo = _glb_sans_materiaux(p, d_modele / "modele_geometrie.glb")
            if geo.get("ok"):
                livraison["modele_geometrie"] = geo["fichier"]
            else:
                errors.append(geo.get("error", "Geometry export failed"))

    p_coul = d_modele / "modele_couleurs.glb"
    p_geo = d_modele / "modele_geometrie.glb"
    if p_coul.is_file() and not p_geo.is_file():
        geo = _glb_sans_materiaux(p_coul, p_geo)
        if geo.get("ok"):
            livraison["modele_geometrie"] = str(p_geo)
    if p_coul.is_file() and "modele_couleurs" not in livraison:
        livraison["modele_couleurs"] = str(p_coul)
    if p_geo.is_file() and "modele_geometrie" not in livraison:
        livraison["modele_geometrie"] = str(p_geo)

    # Mouvement : déplacer d'abord tout reliquat de l'ancien alias motion/ vers mouvement/ puis supprimer motion/
    old_motion = run_dir / "motion"
    if avec_mouvement and old_motion.is_dir():
        for mf in list(old_motion.iterdir()):
            if mf.is_file():
                _mv(mf, d_mouv / mf.name)
            elif mf.is_dir() and not (d_mouv / mf.name).exists():
                shutil.move(str(mf), str(d_mouv / mf.name))
    if old_motion.is_dir():
        shutil.rmtree(old_motion, ignore_errors=True)

    if avec_mouvement:
        if rigged_mesh and Path(rigged_mesh).is_file():
            p = _mv(Path(rigged_mesh), d_mouv / "mouvement_couleurs.glb")
            if p:
                livraison["mouvement_couleurs"] = str(p)
                geo = _glb_sans_materiaux(p, d_mouv / "mouvement_geometrie.glb")
                if geo.get("ok"):
                    livraison["mouvement_geometrie"] = geo["fichier"]
                else:
                    errors.append(geo.get("error", "Motion geometry export failed"))

        m_coul = d_mouv / "mouvement_couleurs.glb"
        m_geo = d_mouv / "mouvement_geometrie.glb"
        if m_coul.is_file() and not m_geo.is_file():
            geo = _glb_sans_materiaux(m_coul, m_geo)
            if geo.get("ok"):
                livraison["mouvement_geometrie"] = str(m_geo)
        if m_coul.is_file() and "mouvement_couleurs" not in livraison:
            livraison["mouvement_couleurs"] = str(m_coul)
        if m_geo.is_file() and "mouvement_geometrie" not in livraison:
            livraison["mouvement_geometrie"] = str(m_geo)

    # 2) REFERENCE retenue (face + vues retenues + photo source, zéro brouillon anat_/cand_/_blanc/_try)
    if front_reference and Path(front_reference).is_file():
        p = _mv(Path(front_reference), d_ref / "face.png")
        if p:
            livraison["reference_face"] = str(p)
    for suffixe, nom in (("_reference_mvstrip.png", "mvstrip.png"),
                         ("_reference_v2.png", "cote_droit.png"),
                         ("_reference_v3.png", "dos.png"),
                         ("_reference_v4.png", "cote_gauche.png"),
                         ("_reference.png", "face.png")):
        for base in (run_dir, run_dir / "models", run_dir / "references", run_dir / "work"):
            if not base.is_dir():
                continue
            for src in list(base.glob("*" + suffixe)) + list(base.glob(suffixe.lstrip("_"))):
                if not src.is_file():
                    continue
                if _est_intermediaire_reference(src, run_dir):
                    _mv(src, d_travail / src.name)
                    continue
                if (d_ref / nom).resolve() != src.resolve():
                    res_mv = _mv(src, d_ref / nom)
                    if res_mv and nom == "face.png":
                        livraison["reference_face"] = str(res_mv)

    dossiers_deja_ranges = tuple(
        d.resolve()
        for d in (
            d_ref, d_modele, d_travail, d_journal, d_apercus, d_mouv, d_prompt,
            run_dir / "_essais_face3d",
            run_dir / "_essais_vues",
            run_dir / "_vlm_blanc",
            run_dir / "work" / "_essais_face3d",
            run_dir / "work" / "_essais_vues",
            run_dir / "work" / "_vlm_blanc",
        )
    )
    for base in (run_dir / "models", run_dir):
        if not base.is_dir():
            continue
        for src in (
            list(base.rglob("*reference*.png"))
            + list(base.rglob("*mvstrip*.png"))
            + list(base.rglob("*volu*.png"))
            + list(base.rglob("*_anat_*"))
            + list(base.rglob("*anat_*"))
            + list(base.rglob("cand_*"))
            + list(base.rglob("*_blanc.png"))
        ):
            if not src.is_file():
                continue
            src_res = src.resolve()
            if any(src_res == d or d in src_res.parents for d in dossiers_deja_ranges):
                if _est_intermediaire_reference(src, run_dir) and d_travail.resolve() not in src_res.parents:
                    _mv(src, d_travail / src.name)
                continue
            if _est_intermediaire_reference(src, run_dir):
                _mv(src, d_travail / src.name)
            else:
                _mv(src, d_ref / src.name)

    for _f_ref in list(d_ref.iterdir()):
        if _f_ref.is_file() and _est_intermediaire_reference(_f_ref, run_dir):
            _mv(_f_ref, d_travail / _f_ref.name)

    # 3) APERCUS & PLANCHES : renommage propre (vue_face, vue_droite, vue_dos, vue_gauche), zéro doublon verifications/apercus
    cibles_planches = [(run_id + "_GEOMETRIE.png", d_apercus / "GEOMETRIE.png")]
    if avec_mouvement:
        cibles_planches.append((run_id + "_MOUVEMENT_GEOMETRIE.png", d_apercus / "MOUVEMENT_GEOMETRIE.png"))
    for motif, dst in cibles_planches:
        for base in (run_dir, run_dir / "models", run_dir / "work"):
            if not base.is_dir():
                continue
            src = base / motif
            if src.is_file():
                _mv(src, dst)
    for src in list(run_dir.rglob("*_GEOMETRIE.png")):
        if src.is_file() and d_apercus not in src.parents and d_mouv not in src.parents:
            _mv(src, d_apercus / "GEOMETRIE.png")
    for base_g in (run_dir, run_dir / "models", run_dir / "work"):
        if not base_g.is_dir():
            continue
        for src in list(base_g.glob("*_GEOMETRIE_*.png")):
            if src.is_file():
                _mv(src, d_apercus / src.name)

    for base_j in (run_dir / "work" / "journal", run_dir / "models" / "journal"):
        if base_j.is_dir():
            for src_j in list(base_j.rglob("*")):
                if src_j.is_file():
                    rel_j = src_j.relative_to(base_j)
                    _mv(src_j, d_journal / rel_j)

    p_planche = d_journal / "planche_identite.png"
    if p_planche.is_file():
        try:
            shutil.copyfile(p_planche, d_apercus / "planche_identite.png")
        except Exception:  # noqa: BLE001
            pass
        livraison["planche_identite"] = str(p_planche)

    # Regrouper et renommer les 4 vues azimutales dans apercus/ sans les laisser dupliquées dans journal/verifications/
    verif_dir = d_journal / "verifications"
    vues_par_az: dict[str, list[Path]] = {az: [] for az in _AZIMUT_NOMS_CLAIRS}
    search_vue_dirs = [d_apercus, verif_dir, run_dir, run_dir / "work", run_dir / "models"]
    for vdir in search_vue_dirs:
        if not vdir.is_dir():
            continue
        for cand in list(vdir.glob("*_vue*.png")):
            if not cand.is_file():
                continue
            m_az = _VUE_AZ_RE.search(cand.name)
            if m_az:
                vues_par_az[m_az.group(1)].append(cand)

    for az, nom_clair in _AZIMUT_NOMS_CLAIRS.items():
        cands_az = [c for c in vues_par_az[az] if c.is_file()]
        cible = d_apercus / nom_clair
        if not cands_az:
            continue
        cands_az.sort(key=lambda c: _score_vue_apercu(c, d_apercus), reverse=True)
        gagnant = cands_az[0]
        if not cible.is_file():
            _mv(gagnant, cible)
        else:
            # Si une vue finale plus récente arrive, remplace l'ancienne ; sinon purge le doublon.
            if gagnant.resolve() != cible.resolve() and _score_vue_apercu(gagnant, d_apercus) > _score_vue_apercu(cible, d_apercus):
                shutil.move(str(gagnant), str(cible))
        for autre in cands_az:
            if autre.is_file() and autre.resolve() != cible.resolve():
                if verif_dir in autre.parents or autre.parent == d_apercus:
                    autre.unlink(missing_ok=True)
                else:
                    _mv(autre, d_travail / autre.name)

    if avec_mouvement:
        src_frames = run_dir / (run_id + "_MOUVEMENT_GEOMETRIE_frames")
        if src_frames.is_dir():
            try:
                shutil.move(str(src_frames), str(d_mouv / "instants_argile"))
            except Exception:  # noqa: BLE001
                pass
        src_comp = run_dir / (run_id + "_COMPOSITE")
        if src_comp.is_dir():
            try:
                shutil.move(str(src_comp), str(d_mouv / "composite"))
            except Exception:  # noqa: BLE001
                pass
        for bvh_src in list(run_dir.glob("*.bvh")) + list((run_dir / "work").glob("*.bvh") if (run_dir / "work").is_dir() else []):
            if bvh_src.is_file():
                _mv(bvh_src, d_mouv / bvh_src.name)

    # 4) PROMPT : un seul exemplaire propre
    vus_prompt = (d_prompt / "prompt.txt").is_file()
    for base in (run_dir / "prompts", run_dir / "models", run_dir / "work", run_dir):
        src = base / (run_id + "_prompt.txt")
        if src.is_file():
            if not vus_prompt:
                _mv(src, d_prompt / "prompt.txt")
                vus_prompt = True
            else:
                src.unlink(missing_ok=True)

    # 5) JOURNAL UNIFIÉ : fusionner audits/ + journal/ (zéro dossier doublon audits/)
    old_audits = run_dir / "audits"
    if old_audits.is_dir():
        for src in list(old_audits.rglob("*")):
            if not src.is_file():
                continue
            if src.name == "final_manifest.json":
                _mv(src, d_journal / "rapport_final.json")
            else:
                rel = src.relative_to(old_audits)
                dst = d_journal / rel
                if not dst.exists():
                    _mv(src, dst)
                elif dst.name == "manifest.json":
                    # Garde les deux contenus pour la fusion rapport.json ci-dessous avant purge
                    extra_manifest = _lire_json_sur(src)
                    if isinstance(extra_manifest, dict):
                        cur_manifest = _lire_json_sur(dst)
                        if isinstance(cur_manifest, dict):
                            cur_manifest.update({k: v for k, v in extra_manifest.items() if k not in cur_manifest})
                            dst.write_text(json.dumps(cur_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
                    src.unlink(missing_ok=True)
                else:
                    src.unlink(missing_ok=True)
        shutil.rmtree(old_audits, ignore_errors=True)

    if (d_journal / "final_manifest.json").is_file():
        if not (d_journal / "rapport_final.json").is_file():
            _mv(d_journal / "final_manifest.json", d_journal / "rapport_final.json")
        else:
            (d_journal / "final_manifest.json").unlink(missing_ok=True)

    # Fusionner manifest.json + audit.json + apps_utilisees.json + *_mesures.json dans journal/rapport.json
    manifest_data = _lire_json_sur(d_journal / "manifest.json")
    audit_data = _lire_json_sur(d_journal / "audit.json")
    apps_data = _lire_json_sur(d_journal / "apps_utilisees.json")
    mesures_collectees: dict[str, Any] = {}
    if verif_dir.is_dir():
        for mf in list(verif_dir.glob("*_mesures.json")):
            m_obj = _lire_json_sur(mf)
            if m_obj is not None:
                mesures_collectees[mf.stem] = m_obj
                mf.unlink(missing_ok=True)

    existing_rapport = _lire_json_sur(d_journal / "rapport.json")
    rapport_fusionne: dict[str, Any] = existing_rapport if isinstance(existing_rapport, dict) else {}
    rapport_fusionne.setdefault("schema", "aurora.3d.rapport.v1")
    rapport_fusionne["run_id"] = run_id
    if manifest_data is not None:
        rapport_fusionne["manifest"] = manifest_data
    if audit_data is not None:
        rapport_fusionne["audit"] = audit_data.get("audit") if isinstance(audit_data, dict) and "audit" in audit_data else audit_data
    if apps_data is not None:
        rapport_fusionne["apps_utilisees"] = apps_data
    if mesures_collectees:
        prev_m = rapport_fusionne.get("mesures") if isinstance(rapport_fusionne.get("mesures"), dict) else {}
        prev_m.update(mesures_collectees)
        rapport_fusionne["mesures"] = prev_m

    if any(k in rapport_fusionne for k in ("manifest", "audit", "apps_utilisees", "mesures")) or (d_journal / "rapport_final.json").is_file():
        (d_journal / "rapport.json").write_text(json.dumps(rapport_fusionne, ensure_ascii=False, indent=2), encoding="utf-8")
        livraison["rapport"] = str(d_journal / "rapport.json")

    if (d_journal / "rapport_final.json").is_file():
        livraison["rapport_final"] = str(d_journal / "rapport_final.json")

    # Supprimer les métadonnées désormais fusionnées dans rapport.json (audit.json est conservé uniquement s'il existait déjà pour compatibilité API/tests)
    for legacy_meta in ("manifest.json", "apps_utilisees.json"):
        (d_journal / legacy_meta).unlink(missing_ok=True)

    if verif_dir.is_dir():
        for rem in list(verif_dir.iterdir()):
            if rem.is_dir() and not any(rem.rglob("*")):
                shutil.rmtree(rem, ignore_errors=True)
        if not any(verif_dir.iterdir()):
            verif_dir.rmdir()

    # 6) ANCIENS dossiers UI (references/ : garder vraie photo utilisateur, supprimer vues abandonnées)
    old_refs = run_dir / "references"
    if old_refs.is_dir():
        try:
            for _f in list(old_refs.iterdir()):
                if _f.is_file() and _f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".avif"):
                    if "synthetic" in _f.name or "_seed" in _f.name or _est_intermediaire_reference(_f, run_dir):
                        continue
                    dst_name = _f.name
                    if not (d_ref / dst_name).exists():
                        shutil.copyfile(_f, d_ref / dst_name)
            shutil.rmtree(old_refs)
            deplaces.append("references/ -> photos gardees dans reference/, vues abandonnees supprimees")
        except Exception:  # noqa: BLE001
            pass

    # 7) TOUT LE RESTE -> travail/ (y compris .ply, rescue_*, _essais_*, models/, work/)
    dossiers_proteges = {
        "prompt", "reference", "modele", "mouvement",
        "journal", "travail", "apercus",
    }
    for base in (run_dir, run_dir / "models", run_dir / "work",
                 run_dir / "rescue", run_dir / "prompts"):
        if not base.is_dir():
            continue
        for src in list(base.iterdir()):
            if src.is_dir():
                if base == run_dir and (
                    src.name.startswith(".")
                    or src.name in dossiers_proteges
                    or src.name in ("models", "work", "rescue", "prompts", "audits", "motion")
                    or (src / "modele").is_dir()
                    or not src.name.startswith(("rescue", "mia_", "matvision", "masques", "essais_", "temp", "tmp", "_"))
                ):
                    continue
                try:
                    dst = d_travail / src.name
                    if not dst.exists():
                        shutil.move(str(src), str(dst))
                        deplaces.append("%s/ -> travail/" % src.name)
                    else:
                        shutil.rmtree(src, ignore_errors=True)
                except Exception:  # noqa: BLE001
                    pass
                continue
            if base == run_dir and src.name == "LISEZMOI.txt":
                continue
            if base == run_dir and src.name in dossiers_proteges:
                continue
            # Tout .ply / _mesh.glb / brouillon restant part dans travail/ pour purge propre
            _mv(src, d_travail / src.name)

    # Validation GLB avant purge des brouillons lourds
    required = [d_modele / "modele_couleurs.glb", d_modele / "modele_geometrie.glb"]
    if avec_mouvement:
        required.extend([d_mouv / "mouvement_couleurs.glb", d_mouv / "mouvement_geometrie.glb"])
    import glb_io
    for path in required:
        try:
            glb_io.load(path)
        except (OSError, ValueError, KeyError) as exc:
            errors.append(f"{path.name}: {exc}")

    # Purge automatique des brouillons lourds par défaut (AURORA_KEEP_WORK=0, compat AURORA_GARDER_TRAVAIL=0)
    keep_work = (
        os.environ.get("AURORA_KEEP_WORK") == "1"
        or os.environ.get("AURORA_GARDER_TRAVAIL") == "1"
    )
    if not errors and not keep_work:
        for wipe_dir in (
            d_travail,
            run_dir / "work",
            run_dir / "rescue",
            run_dir / "models",
            run_dir / "prompts",
            run_dir / "audits",
            run_dir / "motion",
        ):
            if wipe_dir.is_dir():
                shutil.rmtree(wipe_dir, ignore_errors=True)
        for extra_dir in (
            list(run_dir.glob("_essais_*"))
            + list(run_dir.glob("essais_*"))
            + list(run_dir.glob("rescue_*"))
            + list(run_dir.glob("*_masques"))
        ):
            if extra_dir.is_dir():
                shutil.rmtree(extra_dir, ignore_errors=True)
        for ply_file in list(run_dir.glob("*.ply")):
            if ply_file.is_file():
                ply_file.unlink(missing_ok=True)
        essais_sib = run_dir.parent / f"essais_{run_id}"
        if essais_sib.is_dir():
            shutil.rmtree(essais_sib, ignore_errors=True)

    # Suppression de TOUT dossier vide (y compris mouvement/ si statique, prompt/ ou apercus/ s'ils sont vides)
    for base in ("models", "work", "rescue", "motion", "prompts", "audits",
                 "mouvement", "prompt", "reference", "apercus", "journal", "travail"):
        d = run_dir / base
        try:
            if d.is_dir():
                # Retirer aussi les sous-dossiers vides
                for sub in sorted([p for p in d.rglob("*") if p.is_dir()], reverse=True):
                    if not any(sub.iterdir()):
                        sub.rmdir()
                if not any(d.iterdir()):
                    d.rmdir()
        except Exception:  # noqa: BLE001
            pass

    if not avec_mouvement and d_mouv.is_dir() and not any(d_mouv.rglob("*")):
        shutil.rmtree(d_mouv, ignore_errors=True)

    # 8) LISEZMOI dynamique : liste UNIQUEMENT les dossiers réellement présents
    descriptions = [
        ("prompt", "prompt/     votre demande (un seul exemplaire)"),
        ("reference", "reference/  les images de référence retenues (face, photo source, vues retenues)"),
        ("modele", "modele/     modele_couleurs.glb + modele_geometrie.glb (sans matériaux)"),
        ("mouvement", "mouvement/  animation et/ou rig (mouvement_couleurs.glb + mouvement_geometrie.glb)"),
        ("apercus", "apercus/    vues finales lisibles (vue_face, vue_droite, vue_dos, vue_gauche, GEOMETRIE)"),
        ("journal", "journal/    rapport unifié (rapport.json, rapport_final.json, planche_identite)"),
        ("travail", "travail/    intermédiaires de travail (conservés car AURORA_KEEP_WORK=1)"),
    ]
    arborescence_presente: list[str] = []
    lignes_lisezmoi: list[str] = []
    for nom_dossier, ligne in descriptions:
        if (run_dir / nom_dossier).is_dir() and any((run_dir / nom_dossier).rglob("*")):
            arborescence_presente.append(f"{nom_dossier}/")
            lignes_lisezmoi.append(ligne)
    try:
        (run_dir / "LISEZMOI.txt").write_text("\n".join(lignes_lisezmoi) + "\n", encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    return {
        "ok": not errors,
        "error": "; ".join(errors) if errors else None,
        "livraison": livraison,
        "deplaces": len(deplaces),
        "avec_mouvement": avec_mouvement,
        "arborescence": arborescence_presente,
    }


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--final-mesh", default=None)
    ap.add_argument("--rigged-mesh", default=None)
    ap.add_argument("--front-reference", default=None)
    a = ap.parse_args()
    print(json.dumps(organiser(a.run_dir, a.run_id, final_mesh=a.final_mesh,
                               rigged_mesh=a.rigged_mesh,
                               front_reference=a.front_reference),
                     ensure_ascii=False))
