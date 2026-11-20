"""Routes HTTP Flask `/api/dcc/*` pour le Pont Universel DCC / Moteurs 3D."""
from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Any

from flask import Blueprint, current_app, jsonify, request

_ROUTES_DIR = Path(__file__).resolve().parent
_APP_DIR = _ROUTES_DIR.parent
_SERVICES_DIR = _APP_DIR / "python-services"
if str(_SERVICES_DIR) not in sys.path:
    sys.path.insert(0, str(_SERVICES_DIR))

from dcc_bridge_manager import DCCBridgeManager  # noqa: E402

dcc_bp = Blueprint("dcc_bp", __name__)
_DEFAULT_MANAGER: DCCBridgeManager | None = None


def _resolve_workspace() -> Path:
    bridge_mod = sys.modules.get("bridge_server")
    ws = getattr(bridge_mod, "WORKSPACE", None) if bridge_mod is not None else None
    if ws:
        p = Path(str(ws)).expanduser().resolve()
        return p.parent if (p.name == "application" and (p.parent / "agi_core").is_dir()) else p
    return _APP_DIR.parent


def _get_manager() -> DCCBridgeManager:
    global _DEFAULT_MANAGER
    override = current_app.config.get("DCC_BRIDGE_MANAGER") if current_app else None
    if isinstance(override, DCCBridgeManager):
        return override
    if _DEFAULT_MANAGER is None:
        _DEFAULT_MANAGER = DCCBridgeManager(workspace=_resolve_workspace())
    return _DEFAULT_MANAGER


def _json_body() -> dict[str, Any]:
    data = request.get_json(force=True, silent=True)
    return data if isinstance(data, dict) else {}


@dcc_bp.route("/api/dcc/catalog", methods=["GET"])
def dcc_catalog():
    mgr = _get_manager()
    catalog = mgr.get_catalog()
    return jsonify({"ok": True, "count": len(catalog), "apps": list(catalog.values()), "catalog": catalog})


@dcc_bp.route("/api/dcc/status", methods=["GET"])
def dcc_status():
    mgr = _get_manager()
    fast_param = request.args.get("fast", "1").strip().lower()
    fast = fast_param not in {"0", "false", "no"}
    mission_id = request.args.get("mission_id") or None
    apps = mgr.discover_all(fast=fast, record_audit=False)
    summary = mgr.runtime_summary(fast=True)
    traceability = mgr.format_user_traceability_summary(mission_id=mission_id)
    return jsonify({"ok": True, "apps": apps, "summary": summary, "traceability": traceability})


@dcc_bp.route("/api/dcc/discover", methods=["POST"])
def dcc_discover():
    mgr = _get_manager()
    body = _json_body()
    app_ids = body.get("app_ids")
    if app_ids is not None and not isinstance(app_ids, list):
        return jsonify({"ok": False, "error": "app_ids must be a list"}), 400
    fast = bool(body.get("fast", False))
    record_audit = bool(body.get("record_audit", True))
    mission_id = body.get("mission_id") or None
    apps = mgr.discover_all(app_ids=app_ids, fast=fast, record_audit=record_audit, mission_id=mission_id)
    return jsonify({
        "ok": True,
        "apps": apps,
        "discovered_count": sum(1 for a in apps if a.get("installed")),
        "summary": mgr.runtime_summary(fast=True),
    })


@dcc_bp.route("/api/dcc/register", methods=["POST"])
def dcc_register_custom():
    mgr = _get_manager()
    body = _json_body()
    app_id = str(body.get("app_id") or "").strip()
    label = str(body.get("label") or "").strip()
    if not app_id or not label:
        return jsonify({"ok": False, "error": "app_id and label are required"}), 400
    try:
        res = mgr.register_custom_app(
            app_id,
            label=label,
            binaries=body.get("binaries"),
            category=str(body.get("category") or "custom_dcc"),
            cli_template=body.get("cli_template"),
            default_port=body.get("default_port"),
            protocol=str(body.get("protocol") or "cli"),
            capabilities=body.get("capabilities"),
            formats=body.get("formats"),
            search_globs=body.get("search_globs"),
            install_spec=body.get("install_spec"),
            connector_template=body.get("connector_template"),
            description=str(body.get("description") or ""),
            mission_id=body.get("mission_id") or None,
        )
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@dcc_bp.route("/api/dcc/connect", methods=["POST"])
def dcc_connect():
    mgr = _get_manager()
    body = _json_body()
    app_id = str(body.get("app_id") or "").strip()
    if not app_id:
        return jsonify({"ok": False, "error": "app_id is required"}), 400
    try:
        res = mgr.connect_app(
            app_id,
            project_path=body.get("project_path"),
            port=body.get("port"),
            launch_live=bool(body.get("launch_live", False)),
            mission_id=body.get("mission_id") or None,
        )
        return jsonify(res)
    except KeyError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except (ValueError, OSError, RuntimeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@dcc_bp.route("/api/dcc/execute", methods=["POST"])
def dcc_execute():
    mgr = _get_manager()
    body = _json_body()
    app_id = str(body.get("app_id") or "").strip()
    task = str(body.get("task") or body.get("action") or "health").strip()
    if not app_id:
        return jsonify({"ok": False, "error": "app_id is required"}), 400
    payload = body.get("payload")
    if payload is not None and not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "payload must be an object"}), 400
    try:
        res = mgr.execute_task(
            app_id,
            task,
            payload=payload,
            project_path=body.get("project_path"),
            input_path=body.get("input_path"),
            output_path=body.get("output_path"),
            ephemeral=bool(body.get("ephemeral", False)),
            keep_installed=bool(body.get("keep_installed", False)),
            install_kwargs=body.get("install_kwargs") if isinstance(body.get("install_kwargs"), dict) else None,
            mission_id=body.get("mission_id") or None,
        )
        return jsonify(res)
    except KeyError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except (ValueError, FileNotFoundError, OSError, RuntimeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@dcc_bp.route("/api/dcc/install", methods=["POST"])
def dcc_install():
    mgr = _get_manager()
    body = _json_body()
    app_id = str(body.get("app_id") or "").strip()
    if not app_id:
        return jsonify({"ok": False, "error": "app_id is required"}), 400
    try:
        res = mgr.install_app(
            app_id,
            connector_only=bool(body.get("connector_only", False)),
            project_path=body.get("project_path"),
            archive_url=body.get("archive_url"),
            archive_path=body.get("archive_path"),
            expected_sha256=body.get("sha256"),
            version=body.get("version"),
            force=bool(body.get("force", False)),
            mission_id=body.get("mission_id") or None,
        )
        return jsonify(res)
    except KeyError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except (ValueError, FileNotFoundError, OSError, RuntimeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@dcc_bp.route("/api/dcc/uninstall", methods=["POST"])
def dcc_uninstall():
    mgr = _get_manager()
    body = _json_body()
    app_id = str(body.get("app_id") or "").strip()
    if not app_id:
        return jsonify({"ok": False, "error": "app_id is required"}), 400
    purge = bool(body.get("purge_connector", True))
    mission_id = body.get("mission_id") or None
    res = mgr.uninstall_app(app_id, purge_connector=purge, mission_id=mission_id)
    if res.get("refused"):
        return jsonify(res), 403
    return jsonify(res)


@dcc_bp.route("/api/dcc/audit", methods=["GET"])
def dcc_audit():
    mgr = _get_manager()
    mission_id = request.args.get("mission_id") or None
    since_raw = request.args.get("since_ts")
    limit_raw = request.args.get("limit", "100")
    since_ts = float(since_raw) if since_raw else None
    try:
        limit = max(1, min(1000, int(limit_raw)))
    except ValueError:
        limit = 100
    entries = mgr.read_audit_entries(mission_id=mission_id, since_ts=since_ts, limit=limit)
    chain = mgr.verify_audit_chain()
    summary = mgr.format_user_traceability_summary(mission_id=mission_id, since_ts=since_ts)
    return jsonify({
        "ok": True,
        "entries": entries,
        "chain": chain,
        "chain_valid": chain["valid"],
        "summary": summary,
    })
