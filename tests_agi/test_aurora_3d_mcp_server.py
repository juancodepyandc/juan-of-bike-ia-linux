"""Tests d'intégration complets pour le serveur MCP Aurora 3D Studio & routes HTTP Bridge."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import trimesh

os.environ.setdefault("AURORA_VITE_SUPERVISOR", "0")

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_DIR = REPO_ROOT / "application"
SERVICES_DIR = APP_DIR / "python-services"
for _p in (str(REPO_ROOT), str(APP_DIR), str(SERVICES_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from flask import Flask  # noqa: E402

from agi_core.context import (  # noqa: E402
    discover_mcp,
    get_mcp_prompt,
    invoke_mcp_tool,
    list_mcp_catalog,
    probe_mcp_tools,
    read_mcp_resource,
)
from agi_core.mcp_transport import close_mcp_sessions  # noqa: E402
import aurora_3d_mcp_server as studio_srv  # noqa: E402
from routes.mcp_bp_routes import mcp_bp  # noqa: E402


EXPECTED_TOOLS = {
    "plan_3d_strategy",
    "generate_procedural_or_cad_3d",
    "compose_multi_entity_scene",
    "rig_glb_universal",
    "animate_glb_multiphysics",
    "render_f3d_multiview",
    "inspect_3d_quality_full",
    "dcc_discover_and_manage",
    "dcc_execute_bridge",
}


def _make_sample_character_glb(dest: Path) -> Path:
    """Create a realistic colored multi-limb articulated silhouette GLB for rig/f3d/audit tests."""
    torso = trimesh.creation.box(extents=[0.42, 0.56, 0.24])
    torso.apply_translation([0.0, 1.05, 0.0])
    torso.visual.vertex_colors = [45, 95, 165, 255]

    head = trimesh.creation.icosphere(subdivisions=2, radius=0.16)
    head.apply_translation([0.0, 1.52, 0.0])
    head.visual.vertex_colors = [225, 175, 138, 255]

    arm_l = trimesh.creation.cylinder(radius=0.065, height=0.52, sections=16)
    arm_l.apply_translation([0.31, 1.02, 0.0])
    arm_l.visual.vertex_colors = [195, 72, 62, 255]

    arm_r = trimesh.creation.cylinder(radius=0.065, height=0.52, sections=16)
    arm_r.apply_translation([-0.31, 1.02, 0.0])
    arm_r.visual.vertex_colors = [195, 72, 62, 255]

    leg_l = trimesh.creation.cylinder(radius=0.085, height=0.72, sections=16)
    leg_l.apply_translation([0.12, 0.36, 0.0])
    leg_l.visual.vertex_colors = [55, 60, 72, 255]

    leg_r = trimesh.creation.cylinder(radius=0.085, height=0.72, sections=16)
    leg_r.apply_translation([-0.12, 0.36, 0.0])
    leg_r.visual.vertex_colors = [55, 60, 72, 255]

    combined = trimesh.util.concatenate([torso, head, arm_l, arm_r, leg_l, leg_r])
    combined.export(str(dest))
    return dest


def _python_du_studio_sur_le_poste() -> Path | None:
    """L'interpréteur que `.mcp.json` déclare pour aurora-3d-studio, s'il existe sur cette machine."""
    try:
        commande = json.loads((REPO_ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["aurora-3d-studio"]["command"]
    except (OSError, ValueError, KeyError):
        return None
    return Path(commande) if Path(commande).is_file() else None


# Ces tests lancent le serveur tel que le poste le déclare (interpréteur du venv de /home/juan/AuroraIA,
# configuration .aurora/ hors dépôt) : sur une autre machine, ils ne mesurent que l'absence de cette installation.
SUR_LE_POSTE = unittest.skipUnless(
    _python_du_studio_sur_le_poste() is not None and (REPO_ROOT / ".aurora" / "mcp_config.json").is_file(),
    "installation du poste absente : l'interpréteur déclaré par .mcp.json ou .aurora/mcp_config.json manque")


class Aurora3DMCPServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.temp.name)
        self.sample_glb = _make_sample_character_glb(self.tmp_dir / "hero_test.glb")

    def tearDown(self) -> None:
        close_mcp_sessions()
        self.temp.cleanup()

    @SUR_LE_POSTE
    def test_mcp_configs_preserve_existing_servers_and_declare_studio_tools(self) -> None:
        for rel in (".mcp.json", ".aurora/mcp_config.json"):
            cfg_path = REPO_ROOT / rel
            self.assertTrue(cfg_path.is_file(), f"Missing {cfg_path}")
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            servers = data.get("mcpServers", {})
            for existing in ("aurora-mcp-hub", "aurora-3d-audit", "aurora-native"):
                self.assertIn(existing, servers, f"Lost server {existing} in {rel}")
            self.assertIn("aurora-3d-studio", servers)
            studio = servers["aurora-3d-studio"]
            self.assertEqual(studio["command"], "/home/juan/AuroraIA/application/.venv/bin/python")
            self.assertEqual(
                studio["args"],
                ["/home/juan/AuroraIA/application/python-services/aurora_3d_mcp_server.py"],
            )
            self.assertTrue(studio.get("persistent"))
            self.assertEqual(studio.get("env"), {"PYTHONIOENCODING": "utf-8"})
            declared = {t["name"] for t in studio.get("tools", [])}
            self.assertEqual(declared, EXPECTED_TOOLS)

    @SUR_LE_POSTE
    def test_live_stdio_probe_discovers_all_9_tools_and_resources(self) -> None:
        discovered = {s["name"] for s in discover_mcp(str(REPO_ROOT))}
        self.assertTrue({"aurora-mcp-hub", "aurora-3d-audit", "aurora-native", "aurora-3d-studio"} <= discovered)

        probed = probe_mcp_tools(str(REPO_ROOT), server_name="aurora-3d-studio", probe=True, timeout=15.0)
        self.assertEqual(probed["errors"], [], probed)
        self.assertEqual(probed["servers"], ["aurora-3d-studio"])
        live_names = {t["name"] for t in probed["tools"] if t.get("status") == "live_probed"}
        self.assertEqual(live_names, EXPECTED_TOOLS)

        res_list = list_mcp_catalog(str(REPO_ROOT), "aurora-3d-studio", "resources", timeout=12.0)
        uris = {r["uri"] for r in res_list["items"]}
        self.assertEqual(uris, {"aurora://3d/capabilities", "aurora://3d/dcc-apps", "aurora://3d/animation-solvers"})

        caps_raw = read_mcp_resource(str(REPO_ROOT), "aurora-3d-studio", "aurora://3d/capabilities", timeout=12.0)
        caps = json.loads(caps_raw["result"]["contents"][0]["text"])
        self.assertEqual(set(caps["tools"]), EXPECTED_TOOLS)
        self.assertIsNotNone(caps["f3d_binary"])

        dcc_raw = read_mcp_resource(str(REPO_ROOT), "aurora-3d-studio", "aurora://3d/dcc-apps", timeout=12.0)
        dcc_data = json.loads(dcc_raw["result"]["contents"][0]["text"])
        self.assertTrue(dcc_data["ok"])
        self.assertGreaterEqual(len(dcc_data["apps"]), 12)

        anim_raw = read_mcp_resource(str(REPO_ROOT), "aurora-3d-studio", "aurora://3d/animation-solvers", timeout=12.0)
        anim_data = json.loads(anim_raw["result"]["contents"][0]["text"])
        self.assertTrue(anim_data["solvers"]["universal_gltf_rigger"]["importable"])

        prompts = list_mcp_catalog(str(REPO_ROOT), "aurora-3d-studio", "prompts", timeout=12.0)
        self.assertEqual([p["name"] for p in prompts["items"]], ["3d-complex-scene-workflow"])
        prompt_res = get_mcp_prompt(
            str(REPO_ROOT),
            "aurora-3d-studio",
            "3d-complex-scene-workflow",
            {"prompt": "Chevalier mécanique articulé", "target_engine": "unity"},
            timeout=12.0,
        )
        self.assertIn("plan_3d_strategy", prompt_res["result"]["messages"][0]["content"]["text"])

    @SUR_LE_POSTE
    def test_live_stdio_invoke_dcc_rig_f3d_and_audit(self) -> None:
        # 1. dcc_discover_and_manage
        dcc_res = invoke_mcp_tool(
            str(REPO_ROOT),
            "aurora-3d-studio",
            "dcc_discover_and_manage",
            {"action": "discover_all", "fast": True},
            timeout=20.0,
        )
        dcc_out = dcc_res["result"]["structuredContent"]
        self.assertTrue(dcc_out["ok"], dcc_out)
        self.assertEqual(json.loads(dcc_res["result"]["content"][0]["text"])["discovered_count"], dcc_out["discovered_count"])
        app_ids = {a["app_id"] for a in dcc_out["apps"]}
        self.assertTrue({"blender", "unity", "unreal", "fusion360", "godot", "freecad"} <= app_ids)

        # 2. rig_glb_universal
        rigged_glb = self.tmp_dir / "hero_rigged.glb"
        rig_res = invoke_mcp_tool(
            str(REPO_ROOT),
            "aurora-3d-studio",
            "rig_glb_universal",
            {
                "input_glb": str(self.sample_glb),
                "output_glb": str(rigged_glb),
                "prompt": "humanoid robot hero with two arms and two legs",
                "subject_kind": "humanoid",
                "rig_only": True,
                "prefer_blender": False,
            },
            timeout=60.0,
        )
        rig_out = rig_res["result"]["structuredContent"]
        self.assertTrue(rig_out["ok"], rig_out)
        self.assertTrue(rigged_glb.is_file())
        self.assertGreaterEqual(int(rig_out.get("bone_count", 0)), 3)

        # 3. render_f3d_multiview (real /home/juan/.local/bin/f3d 4 views + anti-blowout + silhouette)
        views_dir = self.tmp_dir / "views"
        f3d_res = invoke_mcp_tool(
            str(REPO_ROOT),
            "aurora-3d-studio",
            "render_f3d_multiview",
            {
                "glb_path": str(rigged_glb),
                "output_dir": str(views_dir),
                "resolution": [480, 480],
            },
            timeout=60.0,
        )
        f3d_out = f3d_res["result"]["structuredContent"]
        self.assertTrue(f3d_out["ok"], f3d_out)
        self.assertTrue(f3d_out["all_views_exist"])
        self.assertTrue(f3d_out["anti_blowout_passed"])
        self.assertTrue(f3d_out["silhouette_passed"])
        self.assertLessEqual(f3d_out["max_white_blowout_ratio"], 0.02)
        for vname in ("face", "dos", "gauche", "droite"):
            self.assertTrue((views_dir / f"{vname}.png").is_file())
            self.assertGreater(f3d_out["views"][vname]["fg_pixels"], 100)

        # 4. inspect_3d_quality_full (t_summarize_quality + geometry + motion + components)
        audit_res = invoke_mcp_tool(
            str(REPO_ROOT),
            "aurora-3d-studio",
            "inspect_3d_quality_full",
            {"path": str(rigged_glb), "expected_kind": "humanoid"},
            timeout=45.0,
        )
        audit_out = audit_res["result"]["structuredContent"]
        self.assertTrue(audit_out["ok"], audit_out)
        self.assertEqual(audit_out["schema"], "aurora.audit.summary.v1")
        self.assertIn("engineer_grade", audit_out)
        self.assertTrue(audit_out["geometry"]["ok"])
        self.assertTrue(audit_out["components"]["ok"])
        self.assertIn("has_animations", audit_out["motion"])

    def test_protocol_versions_and_lazy_neighbor_dispatch(self) -> None:
        for proto in ("2024-11-05", "2025-03-26", "2025-06-18"):
            init = studio_srv.handle_jsonrpc_message({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": proto},
            })
            self.assertEqual(init["result"]["protocolVersion"], proto)
            self.assertEqual(init["result"]["serverInfo"]["name"], "aurora-3d-studio")

        self.assertIsNone(studio_srv.handle_jsonrpc_message({
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
        }))
        ping = studio_srv.handle_jsonrpc_message({"jsonrpc": "2.0", "id": "p1", "method": "ping"})
        self.assertEqual(ping["result"], {})

        # Real unmocked in-process calls + schema alignment verification
        drone_glb = self.tmp_dir / "inproc_drone.glb"
        r_cad = studio_srv.handle_jsonrpc_message({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "generate_procedural_or_cad_3d",
                "arguments": {"entity_spec": {"procedural_kind": "drone_quadcopter"}, "output_path": str(drone_glb)},
            },
        })
        self.assertFalse(r_cad["result"]["isError"], r_cad)
        self.assertTrue(drone_glb.is_file())

        # Graceful degradation when an optional neighbor module is missing
        with patch.dict(sys.modules, {"three_d_strategy_planner": None}):
            r_missing_mod = studio_srv.handle_jsonrpc_message({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "plan_3d_strategy", "arguments": {"prompt": "test fallback"}},
            })
            self.assertTrue(r_missing_mod["result"]["isError"])
            self.assertEqual(r_missing_mod["result"]["structuredContent"]["dependency_missing"], "three_d_strategy_planner")

        # Test dcc_execute_bridge & deploy_bridge action end-to-end inside isolated tmp_dir
        r_dep = studio_srv.handle_jsonrpc_message({
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "dcc_discover_and_manage",
                "arguments": {
                    "action": "deploy_bridge",
                    "app_id": "unity",
                    "project_path": str(self.tmp_dir / "uproj"),
                    "mission_id": "mcp_test_mission",
                    "workspace": str(self.tmp_dir),
                    "apps_root": str(self.tmp_dir / "apps"),
                    "bin_dir": str(self.tmp_dir / "bin"),
                    "audit_log_path": str(self.tmp_dir / "audit.jsonl"),
                },
            },
        })
        self.assertFalse(r_dep["result"]["isError"])
        self.assertTrue(r_dep["result"]["structuredContent"]["ok"])

        r_exec = studio_srv.handle_jsonrpc_message({
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "dcc_execute_bridge",
                "arguments": {
                    "app_id": "unity",
                    "task": "sync_scene",
                    "project_path": str(self.tmp_dir / "uproj_exec"),
                    "mission_id": "mcp_test_mission",
                    "workspace": str(self.tmp_dir),
                    "apps_root": str(self.tmp_dir / "apps"),
                    "bin_dir": str(self.tmp_dir / "bin"),
                    "audit_log_path": str(self.tmp_dir / "audit.jsonl"),
                },
            },
        })
        # Unity binary is absent on host so connector_staged reports structured isError=True cleanly
        exec_sc = r_exec["result"]["structuredContent"]
        self.assertEqual(exec_sc.get("app_id"), "unity", r_exec["result"])
        self.assertEqual(exec_sc["mode"], "connector_staged")

    @SUR_LE_POSTE
    def test_real_unmocked_stdio_strategy_cad_animate_and_compose(self) -> None:
        # 1. Real plan_3d_strategy over stdio MCP with explicit mode="off" & style="cartoon_2d_flat"
        plan_res = invoke_mcp_tool(
            str(REPO_ROOT),
            "aurora-3d-studio",
            "plan_3d_strategy",
            {
                "prompt": "un drone quadricoptère",
                "mode": "off",
                "style": "cartoon_2d_flat",
            },
            timeout=20.0,
        )
        plan_out = plan_res["result"]["structuredContent"]
        self.assertTrue(plan_out.get("ok", True), plan_out)
        self.assertTrue(plan_out.get("requires_volumization_2d"), plan_out)
        self.assertFalse(any(s.get("phase") == "kinematic_animation" for s in plan_out.get("vram_schedule") or []), plan_out)
        self.assertGreaterEqual(int(plan_out.get("entity_count", 0)), 1)

        # 2. Real generate_procedural_or_cad_3d over stdio MCP (prompt + entity_spec)
        drone_glb = self.tmp_dir / "real_drone.glb"
        cad_res = invoke_mcp_tool(
            str(REPO_ROOT),
            "aurora-3d-studio",
            "generate_procedural_or_cad_3d",
            {
                "prompt": "un drone quadricoptère",
                "entity_spec": {"procedural_kind": "drone_quadcopter"},
                "output_path": str(drone_glb),
            },
            timeout=30.0,
        )
        cad_out = cad_res["result"]["structuredContent"]
        self.assertTrue(cad_out["ok"], cad_out)
        self.assertEqual(cad_out["procedural_kind"], "drone_quadcopter")
        self.assertTrue(drone_glb.is_file())
        self.assertGreater(int(cad_out.get("verts", 0)), 0)

        # Also test prompt-only fallback resolution via plan_3d_strategy -> generate_procedural_or_cad_entity
        gears_glb = self.tmp_dir / "real_gears.glb"
        gears_res = invoke_mcp_tool(
            str(REPO_ROOT),
            "aurora-3d-studio",
            "generate_procedural_or_cad_3d",
            {
                "prompt": "engrenages mécaniques d'horlogerie",
                "output_path": str(gears_glb),
            },
            timeout=30.0,
        )
        gears_out = gears_res["result"]["structuredContent"]
        self.assertTrue(gears_out["ok"], gears_out)
        self.assertTrue(gears_glb.is_file())

        # 3. Real animate_glb_multiphysics over stdio MCP with duration_seconds=1.5
        drone_anim_glb = self.tmp_dir / "real_drone_animated.glb"
        anim_res = invoke_mcp_tool(
            str(REPO_ROOT),
            "aurora-3d-studio",
            "animate_glb_multiphysics",
            {
                "input_glb": str(drone_glb),
                "output_glb": str(drone_anim_glb),
                "prompt": "rotors en rotation continue et flottement léger",
                "duration_seconds": 1.5,
            },
            timeout=45.0,
        )
        anim_out = anim_res["result"]["structuredContent"]
        self.assertTrue(anim_out["ok"], anim_out)
        self.assertTrue(drone_anim_glb.is_file())
        self.assertEqual(float(anim_out.get("duration", 1.5)), 1.5)

        # 4. Real compose_multi_entity_scene over stdio MCP with "path" key & layout={"relation_hint": "side_by_side"}
        scene_glb = self.tmp_dir / "real_composed_scene.glb"
        comp_res = invoke_mcp_tool(
            str(REPO_ROOT),
            "aurora-3d-studio",
            "compose_multi_entity_scene",
            {
                "entities": [{"path": str(drone_anim_glb)}, {"path": str(gears_glb)}],
                "layout": {"relation_hint": "side_by_side"},
                "output_glb": str(scene_glb),
            },
            timeout=45.0,
        )
        comp_out = comp_res["result"]["structuredContent"]
        self.assertTrue(comp_out["ok"], comp_out)
        self.assertTrue(scene_glb.is_file())
        self.assertEqual(comp_out["entity_count"], 2)
        self.assertEqual(comp_out["relation_hint"], "side_by_side")

    def test_flask_mcp_blueprint_and_bridge_3d_routes(self) -> None:
        # 1. Standalone mcp_bp app tests
        app = Flask(__name__)
        app.config["TESTING"] = True
        app.config["MCP_WORKSPACE"] = str(REPO_ROOT)
        app.register_blueprint(mcp_bp)
        client = app.test_client()

        r_srv = client.get("/api/mcp/servers?probe=1&server=aurora-3d-studio")
        self.assertEqual(r_srv.status_code, 200)
        srv_json = r_srv.get_json()
        self.assertTrue(srv_json["ok"])
        self.assertIn("aurora-3d-studio", srv_json["servers"])
        self.assertEqual({t["name"] for t in srv_json["tools"]}, EXPECTED_TOOLS)

        # Initialize + notifications/initialized + tools/list + tools/call
        r_init = client.post("/api/mcp", json={
            "jsonrpc": "2.0",
            "id": 10,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18"},
        })
        self.assertEqual(r_init.status_code, 200)
        self.assertIn("Mcp-Session-Id", r_init.headers)
        self.assertEqual(r_init.get_json()["result"]["serverInfo"]["name"], "aurora-3d-studio")

        r_notif = client.post("/api/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual(r_notif.status_code, 202)

        r_list = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 11, "method": "tools/list", "params": {}})
        self.assertEqual(r_list.status_code, 200)
        self.assertEqual({t["name"] for t in r_list.get_json()["result"]["tools"]}, EXPECTED_TOOLS)

        r_call = client.post("/api/mcp", json={
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {"name": "inspect_3d_quality_full", "arguments": {"path": str(self.sample_glb)}},
        })
        self.assertEqual(r_call.status_code, 200)
        call_res = r_call.get_json()["result"]
        self.assertFalse(call_res["isError"], call_res)
        self.assertTrue(call_res["structuredContent"]["ok"])

        # Explicit ?transport=stdio path roundtrip through call_mcp_stdio : lance l'interpréteur du poste.
        if _python_du_studio_sur_le_poste() is None:
            self.skipTest("aller-retour stdio : interpréteur du poste déclaré par .mcp.json absent")
        r_stdio = client.post(
            "/api/mcp?server=aurora-3d-studio&transport=stdio",
            json={"jsonrpc": "2.0", "id": 13, "method": "tools/list", "params": {}},
        )
        self.assertEqual(r_stdio.status_code, 200)
        self.assertEqual({t["name"] for t in r_stdio.get_json()["result"]["tools"]}, EXPECTED_TOOLS)

        # Unknown server -> 404 JSON-RPC error
        r_missing = client.post(
            "/api/mcp?server=unknown-server",
            json={"jsonrpc": "2.0", "id": 14, "method": "tools/list", "params": {}},
        )
        self.assertEqual(r_missing.status_code, 404)

        # Malformed JSON -> 400 JSON-RPC Parse Error -32700
        r_bad = client.post("/api/mcp", data=b"{not-json", content_type="application/json")
        self.assertEqual(r_bad.status_code, 400)
        self.assertEqual(r_bad.get_json()["error"]["code"], -32700)

        # 2. Verify bridge_server registers mcp_bp + vite_bp and both resolve without vite_catchall shadowing
        bridge_src = (APP_DIR / "bridge_server.py").read_text(encoding="utf-8")
        self.assertIn("from routes.mcp_bp_routes import mcp_bp", bridge_src)
        self.assertIn("app.register_blueprint(mcp_bp)", bridge_src)

        from routes.vite_bp_routes import vite_bp

        combined_app = Flask(__name__)
        combined_app.config["TESTING"] = True
        combined_app.config["MCP_WORKSPACE"] = str(REPO_ROOT)
        # Register vite_bp before mcp_bp just like bridge_server.__main__
        combined_app.register_blueprint(vite_bp)
        combined_app.register_blueprint(mcp_bp)

        bridge_client = combined_app.test_client()
        rule_paths = {rule.rule for rule in combined_app.url_map.iter_rules()}
        self.assertTrue({"/api/mcp", "/api/mcp/servers", "/api/3d/strategy-plan", "/api/3d/animate-multiphysics"} <= rule_paths)

        self.assertEqual(bridge_client.get("/api/mcp/servers").status_code, 200)
        self.assertEqual(bridge_client.post("/api/3d/strategy-plan", json={}).status_code, 400)
        self.assertEqual(bridge_client.post("/api/3d/animate-multiphysics", json={}).status_code, 400)

        # Ensure unavailable neighbor modules fail cleanly with 503 rather than crashing
        with patch.dict(sys.modules, {"three_d_strategy_planner": None, "aurora_gltf_animator": None}):
            self.assertEqual(
                bridge_client.post("/api/3d/strategy-plan", json={"prompt": "test"}).status_code,
                503,
            )
            self.assertEqual(
                bridge_client.post("/api/3d/animate-multiphysics", json={"input_glb": str(self.sample_glb)}).status_code,
                503,
            )

        # Real unmocked calls to POST /api/3d/strategy-plan and POST /api/3d/animate-multiphysics
        r_strat = bridge_client.post("/api/3d/strategy-plan", json={
            "prompt": "un drone quadricoptère",
            "mode": "off",
            "style": "cartoon_2d_flat",
        })
        self.assertEqual(r_strat.status_code, 200)
        strat_json = r_strat.get_json()
        self.assertTrue(strat_json["ok"], strat_json)
        self.assertTrue(strat_json.get("requires_volumization_2d"), strat_json)
        self.assertFalse(any(s.get("phase") == "kinematic_animation" for s in strat_json.get("vram_schedule") or []), strat_json)

        out_anim = self.tmp_dir / "bridge_anim.glb"
        r_vanim = bridge_client.post("/api/3d/animate-multiphysics", json={
            "input_glb": str(self.sample_glb),
            "output_glb": str(out_anim),
            "prompt": "respiration et flottement doux",
            "duration_seconds": 1.2,
            "interpolation": "LINEAR",
        })
        self.assertEqual(r_vanim.status_code, 200, r_vanim.get_json())
        anim_json = r_vanim.get_json()
        self.assertTrue(anim_json["ok"], anim_json)
        self.assertEqual(anim_json["glb_path"], str(out_anim))
        self.assertTrue(out_anim.is_file())


if __name__ == "__main__":
    unittest.main()
