#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hygiene_disque — purge contrôlée des résidus temporaires AuroraIA (/tmp, ComfyUI staging, _envois) et audit racine.

Invariants absolus :
  1. Ne supprime JAMAIS de fichiers récents (`age < max_age_minutes`) afin de protéger tout run actif.
  2. Ne supprime JAMAIS de poids de modèles, de livrables finaux (`application/output/`), ni les sockets/logs actifs (`/tmp/auroraia/*.log`, `launch.lock`, `*-build.json`).
  3. Ne supprime que les fichiers/dossiers appartenant à l'utilisateur courant (`os.geteuid()`).
  4. L'audit racine (`/home/<user>`, `<workspace>`) liste les fichiers douteux ou anciens sans jamais effacer à l'aveugle des scripts/fichiers utilisateur ambigus.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]

_TMP_DIR_PREFIXES = (
    "aurora_",
    "blender_",
    "hymotion_",
    "mvp_selftest_",
    "material_vision_",
    "facerefine_",
    "upright_",
    "bake_ao_",
    "bake_normal_",
    "aurora_roughness_",
    "aurora_emissive_",
)

_TMP_FILE_PATTERNS = (
    "aurora_*.py",
    "aurora_*.glb",
    "aurora_*.png",
    "aurora_*.ply",
    "aurora_*.bvh",
    "aurora_*.json",
    "*_armswing.bvh",
    "*_inplace.bvh",
    "*_aurora_mesh_capture.py",
    "run_mvadapter_clean.py",
    "run_blender_clean.py",
    "render_sota.py",
    "run_benchmark_blender.py",
    "blender_postprocess_sota.py",
    "smoke_test.glb",
    "water_test.glb",
)

# Logs et verrous vivants de la pile AuroraIA dans /tmp/auroraia — protégés de toute purge automatique.
_DAEMON_PROTECTED_FILES = {
    "agi_daemon.log",
    "bridge.log",
    "cloudflared.log",
    "launch.lock",
    "native-build.json",
    "status-watcher.log",
    "tauri-build.log",
    "vite-build.log",
    "vite.log",
    "web-build.json",
}

_MEDIA_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".mp4", ".webm", ".gif"}
_RACINE_EXTS_SUSPECTS = {".glb", ".gltf", ".ply", ".png"}


def _owned_by_current_user(st: os.stat_result) -> bool:
    try:
        return st.st_uid == os.geteuid()
    except AttributeError:
        return True


def _latest_mtime(path: Path) -> float:
    """Retourne le mtime le plus récent entre un chemin et ses descendants (anti-collision run actif)."""
    try:
        latest = path.lstat().st_mtime
    except OSError:
        return time.time()
    if not path.is_dir() or path.is_symlink():
        return latest
    try:
        for child in path.rglob("*"):
            try:
                latest = max(latest, child.lstat().st_mtime)
            except OSError:
                continue
    except OSError:
        pass
    return latest


def _dir_size_and_files(path: Path) -> tuple[int, int]:
    """Calcule `(taille_octets, nb_fichiers)` d'un fichier ou dossier sans suivre les liens symboliques."""
    if path.is_symlink():
        return (0, 0)
    if path.is_file():
        try:
            return (path.lstat().st_size, 1)
        except OSError:
            return (0, 0)
    total_bytes = 0
    total_files = 0
    try:
        for item in path.rglob("*"):
            try:
                if item.is_file() and not item.is_symlink():
                    total_bytes += item.lstat().st_size
                    total_files += 1
            except OSError:
                continue
    except OSError:
        pass
    return (total_bytes, total_files)


def _match_run_id(name: str, run_id: str | None) -> bool:
    if not run_id:
        return False
    clean_id = str(run_id).strip()
    if not clean_id:
        return False
    return clean_id in name


def _remove_target(
    target: Path,
    *,
    now: float,
    cutoff: float,
    run_id: str | None,
    dry_run: bool,
    stats: dict[str, Any],
) -> None:
    try:
        st = target.lstat()
    except OSError:
        return
    if target.is_symlink() or not _owned_by_current_user(st):
        return

    latest = _latest_mtime(target)
    is_targeted_run = _match_run_id(target.name, run_id)
    # Protection stricte : si un run_id spécifique est donné, seuls les artefacts de ce run
    # peuvent contourner le délai minimal ; sinon tout fichier récent (< max_age_minutes) est préservé.
    if latest >= cutoff and not (run_id and is_targeted_run):
        stats["protected_recent"] += 1
        return

    size_bytes, file_count = _dir_size_and_files(target)
    is_dir = target.is_dir()
    if not dry_run:
        try:
            if is_dir:
                shutil.rmtree(target, ignore_errors=False)
                stats["deleted_dirs"] += 1
            else:
                target.unlink(missing_ok=True)
                stats["deleted_files"] += 1
        except OSError as exc:
            stats["errors"].append(f"{target}: {exc}")
            return
    else:
        if is_dir:
            stats["deleted_dirs"] += 1
        else:
            stats["deleted_files"] += 1

    stats["bytes_freed"] += size_bytes
    stats["files_freed_count"] += max(file_count, 1 if not is_dir else 0)
    stats["items"].append({
        "path": str(target),
        "type": "dir" if is_dir else "file",
        "bytes": size_bytes,
        "age_minutes": round(max(0.0, (now - latest) / 60.0), 1),
    })


def _auditer_racine(dossier: Path) -> list[dict[str, Any]]:
    """Signale les fichiers .glb/.gltf/.ply/.png ou scripts hors arborescence à la racine (sans suppression aveugle)."""
    result: list[dict[str, Any]] = []
    if not dossier.is_dir():
        return result
    try:
        for entry in sorted(dossier.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_file() or entry.is_symlink():
                continue
            suf = entry.suffix.lower()
            if suf in _RACINE_EXTS_SUSPECTS or suf == ".py":
                # Ne signale pas les fichiers source légitimes du repo connus uniquement au workspace ?
                # On liste sans effacer : l'appelant/utilisateur décide.
                try:
                    st = entry.lstat()
                    result.append({
                        "path": str(entry),
                        "name": entry.name,
                        "suffix": suf,
                        "bytes": st.st_size,
                        "mtime": round(st.st_mtime, 1),
                    })
                except OSError:
                    continue
    except OSError:
        pass
    return result


def nettoyer_temporaires_run(
    run_id: str | None = None,
    max_age_minutes: int = 30,
    dry_run: bool = False,
    *,
    temp_root: str | Path | None = None,
    workspace_root: str | Path | None = None,
    home_root: str | Path | None = None,
) -> dict[str, Any]:
    """Purge les résidus temporaires AuroraIA expirés dans `/tmp`, ComfyUI staging et `_envois`.

    Protège 100 % des runs actifs (`mtime` récent `< max_age_minutes`), des poids de modèles,
    des livrables finaux dans `application/output/` et des journaux de services actifs (`/tmp/auroraia/`).
    """
    now = time.time()
    max_age_min = max(0, int(max_age_minutes))
    cutoff = now - (max_age_min * 60.0)

    tmp_dir = Path(temp_root) if temp_root is not None else Path(tempfile.gettempdir())
    ws_dir = Path(workspace_root) if workspace_root is not None else _REPO_ROOT
    hm_dir = Path(home_root) if home_root is not None else Path.home()

    def _new_cat() -> dict[str, Any]:
        return {
            "deleted_files": 0,
            "deleted_dirs": 0,
            "files_freed_count": 0,
            "bytes_freed": 0,
            "protected_recent": 0,
            "items": [],
            "errors": [],
        }

    cats = {
        "tmp": _new_cat(),
        "comfyui_input": _new_cat(),
        "comfyui_output": _new_cat(),
        "envois": _new_cat(),
    }

    # 1) /tmp : répertoires et scripts temporaires AuroraIA/Blender/HY-Motion orphelins
    if tmp_dir.is_dir():
        try:
            entries = list(tmp_dir.iterdir())
        except OSError:
            entries = []
        for entry in entries:
            name = entry.name
            if entry.is_dir() and not entry.is_symlink():
                if name.startswith(_TMP_DIR_PREFIXES):
                    _remove_target(entry, now=now, cutoff=cutoff, run_id=run_id, dry_run=dry_run, stats=cats["tmp"])
                elif name == "auroraia":
                    # Protéger les logs/locks vivants dans /tmp/auroraia/ ; ne purger que d'éventuels sous-dossiers de scratch expirés
                    try:
                        for sub in list(entry.iterdir()):
                            if sub.name in _DAEMON_PROTECTED_FILES:
                                continue
                            if sub.is_dir() and not sub.is_symlink():
                                _remove_target(sub, now=now, cutoff=cutoff, run_id=run_id, dry_run=dry_run, stats=cats["tmp"])
                    except OSError:
                        pass
            elif entry.is_file() and not entry.is_symlink():
                if any(fnmatch.fnmatch(name, pat) for pat in _TMP_FILE_PATTERNS):
                    _remove_target(entry, now=now, cutoff=cutoff, run_id=run_id, dry_run=dry_run, stats=cats["tmp"])

    # 2) modele/comfyui/input/* : médias temporaires téléversés pour ComfyUI (jamais les sous-dossiers structurels ni poids)
    comfy_in = ws_dir / "modele" / "comfyui" / "input"
    if comfy_in.is_dir():
        try:
            for item in list(comfy_in.iterdir()):
                if item.is_file() and not item.is_symlink() and item.suffix.lower() in _MEDIA_EXTS:
                    _remove_target(item, now=now, cutoff=cutoff, run_id=run_id, dry_run=dry_run, stats=cats["comfyui_input"])
        except OSError:
            pass

    # 3) modele/comfyui/output/aurora_* : rendus temporaires à plat générés par AuroraIA (préserve aurora_training / aurora_rl_refs)
    comfy_out = ws_dir / "modele" / "comfyui" / "output"
    if comfy_out.is_dir():
        try:
            for item in list(comfy_out.iterdir()):
                if not item.is_file() or item.is_symlink():
                    continue
                if item.name.startswith("aurora_") or (run_id and _match_run_id(item.name, run_id)):
                    if item.suffix.lower() in _MEDIA_EXTS:
                        _remove_target(item, now=now, cutoff=cutoff, run_id=run_id, dry_run=dry_run, stats=cats["comfyui_output"])
        except OSError:
            pass

    # 4) .aurora/identite/_envois/* : copies intermédiaires d'ancres/latents prêtes pour téléversement ComfyUI
    envois_dir = ws_dir / ".aurora" / "identite" / "_envois"
    if envois_dir.is_dir():
        try:
            for item in list(envois_dir.iterdir()):
                if item.is_symlink():
                    continue
                _remove_target(item, now=now, cutoff=cutoff, run_id=run_id, dry_run=dry_run, stats=cats["envois"])
        except OSError:
            pass

    # 5) Audit racine (signalement uniquement — aucune suppression aveugle)
    racine_ws = _auditer_racine(ws_dir)
    racine_home = _auditer_racine(hm_dir) if hm_dir.resolve() != ws_dir.resolve() else []

    total_bytes = sum(c["bytes_freed"] for c in cats.values())
    total_files = sum(c["deleted_files"] for c in cats.values())
    total_dirs = sum(c["deleted_dirs"] for c in cats.values())
    total_files_in_dirs = sum(c["files_freed_count"] for c in cats.values())
    total_protected = sum(c["protected_recent"] for c in cats.values())
    all_errors = [err for c in cats.values() for err in c["errors"]]

    categories_summary = {
        name: {
            "deleted_files": c["deleted_files"],
            "deleted_dirs": c["deleted_dirs"],
            "files_freed_count": c["files_freed_count"],
            "bytes_freed": c["bytes_freed"],
            "mb_freed": round(c["bytes_freed"] / (1024.0 * 1024.0), 3),
            "protected_recent": c["protected_recent"],
        }
        for name, c in cats.items()
    }

    return {
        "ok": not all_errors,
        "dry_run": dry_run,
        "run_id": run_id,
        "max_age_minutes": max_age_min,
        "deleted_files": total_files,
        "deleted_dirs": total_dirs,
        "files_freed_count": total_files_in_dirs,
        "bytes_freed": total_bytes,
        "mb_freed": round(total_bytes / (1024.0 * 1024.0), 3),
        "protected_recent": total_protected,
        "categories": categories_summary,
        "racine_audit": {
            "workspace": racine_ws,
            "home": racine_home,
        },
        "errors": all_errors,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Purge contrôlée des temporaires AuroraIA")
    ap.add_argument("--run-id", default=None, help="Identifiant du run terminé à nettoyer en priorité")
    ap.add_argument("--max-age-minutes", type=int, default=30, help="Âge minimal (min) avant suppression (défaut 30)")
    ap.add_argument("--dry-run", action="store_true", help="Simule sans supprimer")
    ap.add_argument("--pretty", action="store_true", help="Format JSON indenté")
    args = ap.parse_args()
    res = nettoyer_temporaires_run(
        run_id=args.run_id,
        max_age_minutes=args.max_age_minutes,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
