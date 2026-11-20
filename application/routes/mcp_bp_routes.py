"""Routes HTTP Flask `/api/mcp` et `/api/mcp/servers` (MCP Streamable HTTP JSON-RPC 2.0 + Bridge stdio)."""
from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any
import uuid

from flask import Blueprint, current_app, jsonify, request, make_response

_ROUTES_DIR = Path(__file__).resolve().parent
_APP_DIR = _ROUTES_DIR.parent
_SERVICES_DIR = _APP_DIR / "python-services"
_REPO_ROOT = _APP_DIR.parent

for _p in (str(_REPO_ROOT), str(_APP_DIR), str(_SERVICES_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from agi_core.context import call_mcp_stdio, discover_mcp, probe_mcp_tools  # noqa: E402
from aurora_3d_mcp_server import (  # noqa: E402
    SERVER_NAME as STUDIO_SERVER_NAME,
    handle_jsonrpc_message,
)

mcp_bp = Blueprint("mcp_bp", __name__)


def _parse_bool(raw: Any, *, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    if s in {"1", "true", "yes", "on"}:
        return True
    if s in {"0", "false", "no", "off"}:
        return False
    return default


def _resolve_workspace() -> Path:
    if current_app:
        override = current_app.config.get("MCP_WORKSPACE")
        if override:
            p = Path(str(override)).expanduser().resolve()
            if p.is_dir():
                return p
    req_ws = request.args.get("workspace")
    if req_ws:
        p = Path(req_ws).expanduser().resolve()
        if p.is_dir():
            return p
    bridge_mod = sys.modules.get("bridge_server")
    ws = getattr(bridge_mod, "WORKSPACE", None) if bridge_mod is not None else None
    if ws:
        p = Path(str(ws)).expanduser().resolve()
        return p.parent if (p.name == "application" and (p.parent / "agi_core").is_dir()) else p
    return _REPO_ROOT


def _dispatch_single_rpc(
    msg: Any,
    *,
    server_name: str,
    workspace: Path,
    force_stdio: bool,
    timeout: float,
) -> tuple[dict[str, Any] | None, int]:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        req_id = msg.get("id") if isinstance(msg, dict) else None
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32600, "message": "Invalid Request: expected JSON-RPC 2.0 object with method"},
        }, 400

    use_inprocess = (server_name == STUDIO_SERVER_NAME) and not force_stdio
    if use_inprocess:
        resp = handle_jsonrpc_message(msg, workspace=workspace)
        if resp is None:
            return None, 202
        return resp, 200

    servers = discover_mcp(str(workspace))
    srv = next((s for s in servers if s.get("name") == server_name), None)
    if srv is None:
        return {
            "jsonrpc": "2.0",
            "id": msg.get("id"),
            "error": {"code": -32004, "message": f"MCP server '{server_name}' not found"},
        }, 404

    has_id = "id" in msg and msg.get("id") is not None
    method = str(msg.get("method") or "").strip()
    params = msg.get("params")
    if params is None:
        params = {}
    elif not isinstance(params, dict):
        return {
            "jsonrpc": "2.0",
            "id": msg.get("id"),
            "error": {"code": -32602, "message": "Invalid params: expected JSON object"},
        }, 400

    if not has_id or method == "notifications/initialized":
        if has_id:
            return {"jsonrpc": "2.0", "id": msg.get("id"), "result": {}}, 200
        return None, 202

    rpc_resp, err = call_mcp_stdio(srv, method, params, timeout=timeout, cwd=str(workspace))
    if err:
        return {
            "jsonrpc": "2.0",
            "id": msg.get("id"),
            "error": {"code": -32000, "message": err},
        }, 502

    result = rpc_resp.get("result", {}) if isinstance(rpc_resp, dict) else {}
    return {"jsonrpc": "2.0", "id": msg.get("id"), "result": result}, 200


@mcp_bp.route("/api/mcp/servers", methods=["GET"])
def mcp_list_servers():
    """List discovered MCP servers and their tools via `agi_core.context.probe_mcp_tools`."""
    workspace = _resolve_workspace()
    server_name = str(request.args.get("server") or "").strip()
    probe = _parse_bool(request.args.get("probe"), default=False)
    try:
        timeout = max(0.5, min(60.0, float(request.args.get("timeout", "10.0"))))
    except ValueError:
        timeout = 10.0

    try:
        probed = probe_mcp_tools(str(workspace), server_name=server_name, probe=probe, timeout=timeout)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except Exception as exc:
        return jsonify({"ok": False, "error": f"MCP discovery failed: {exc}"}), 500

    discovered = discover_mcp(str(workspace))
    if server_name:
        discovered = [s for s in discovered if s.get("name") == server_name]

    details = []
    for srv in discovered:
        raw_tools = srv.get("tools") or []
        tool_names = [
            t.get("name", "") if isinstance(t, dict) else str(t)
            for t in raw_tools
        ]
        details.append({
            "name": srv.get("name", ""),
            "persistent": bool(srv.get("persistent")),
            "source": srv.get("source", ""),
            "has_command": bool(srv.get("command")),
            "declared_tools_count": len(tool_names),
            "declared_tools": [n for n in tool_names if n],
        })

    return jsonify({
        "ok": True,
        "workspace": str(workspace),
        "probe": probe,
        **probed,
        "server_details": details,
    })


@mcp_bp.route("/api/mcp", methods=["POST"])
def mcp_streamable_http():
    """Streamable HTTP JSON-RPC 2.0 endpoint targeting `aurora-3d-studio` (or `?server=<name>`)."""
    workspace = _resolve_workspace()
    server_name = str(
        request.args.get("server")
        or request.headers.get("X-Aurora-MCP-Server")
        or STUDIO_SERVER_NAME
    ).strip() or STUDIO_SERVER_NAME
    transport = str(request.args.get("transport") or "auto").strip().lower()
    force_stdio = transport == "stdio"

    try:
        timeout = max(1.0, min(600.0, float(request.args.get("timeout", "60.0"))))
    except ValueError:
        timeout = 60.0

    raw_bytes = request.get_data(cache=False) or b""
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        return jsonify({
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32700, "message": f"Parse error: {exc}"},
        }), 400

    session_id = request.headers.get("Mcp-Session-Id") or uuid.uuid4().hex

    if isinstance(payload, list):
        if not payload:
            return jsonify({
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request: empty JSON-RPC batch"},
            }), 400
        responses: list[dict[str, Any]] = []
        for item in payload:
            resp, _code = _dispatch_single_rpc(
                item,
                server_name=server_name,
                workspace=workspace,
                force_stdio=force_stdio,
                timeout=timeout,
            )
            if resp is not None:
                responses.append(resp)
        if not responses:
            empty_resp = make_response("", 202)
            empty_resp.headers["Mcp-Session-Id"] = session_id
            return empty_resp
        out_resp = make_response(jsonify(responses), 200)
        out_resp.headers["Mcp-Session-Id"] = session_id
        return out_resp

    resp, status_code = _dispatch_single_rpc(
        payload,
        server_name=server_name,
        workspace=workspace,
        force_stdio=force_stdio,
        timeout=timeout,
    )
    if resp is None:
        empty_resp = make_response("", 202)
        empty_resp.headers["Mcp-Session-Id"] = session_id
        return empty_resp

    out_resp = make_response(jsonify(resp), status_code)
    out_resp.headers["Mcp-Session-Id"] = session_id
    return out_resp
