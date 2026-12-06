"""Tests pour Pont Universel DCC / Moteurs 3D, cycle de vie autonome et traçabilité SHA-256."""
from __future__ import annotations

import ast
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import zipfile

from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "application"
SERVICES_DIR = APP_DIR / "python-services"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
if str(SERVICES_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICES_DIR))

import blender_locator  # noqa: E402
from dcc_bridge_manager import (  # noqa: E402
    DCC_CATALOG,
    DCCBridgeManager,
    record_dcc_usage,
)
from routes.dcc_bp_routes import dcc_bp  # noqa: E402
from agi_core.mission_agent import AutonomousMissionAgent  # noqa: E402


def _make_portable_tar_gz(archive_path: Path, exe_rel_path: str, version_str: str = "2.4.1") -> str:
    script = (
        "#!/bin/sh\n"
        f"if [ \"$1\" = \"--version\" ]; then echo \"PortableDCC {version_str}\"; exit 0; fi\n"
        "echo \"EXECUTED:$*\"\n"
    ).encode("utf-8")
    with tarfile.open(archive_path, "w:gz") as tf:
        info = tarfile.TarInfo(name=exe_rel_path)
        info.size = len(script)
        info.mode = 0o755
        tf.addfile(info, io.BytesIO(script))
    return hashlib.sha256(archive_path.read_bytes()).hexdigest()


def _make_traversal_tar_gz(archive_path: Path) -> None:
    payload = b"#!/bin/sh\necho pwned\n"
    with tarfile.open(archive_path, "w:gz") as tf:
        info = tarfile.TarInfo(name="../../outside_evil.sh")
        info.size = len(payload)
        info.mode = 0o755
        tf.addfile(info, io.BytesIO(payload))


def _make_traversal_zip(archive_path: Path) -> None:
    with zipfile.ZipFile(archive_path, "w") as zf:
        zf.writestr("../escape.txt", "bad")


class DCCBridgeManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.apps_root = self.root / "dcc_apps"
        self.bin_dir = self.root / "bin"
        self.workspace = self.root / "ws"
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.mgr = DCCBridgeManager(
            apps_root=self.apps_root,
            bin_dir=self.bin_dir,
            workspace=self.workspace,
        )

    def test_catalog_and_real_blender_discovery(self) -> None:
        catalog = self.mgr.get_catalog()
        for expected in (
            "blender", "unity", "unreal", "fusion360", "freecad",
            "openscad", "godot", "houdini", "maya", "cinema4d", "krita",
            "blender_gltfpack_assimp",
        ):
            self.assertIn(expected, catalog)

        apps = self.mgr.discover_all(fast=False, record_audit=False)
        by_id = {item["app_id"]: item for item in apps}
        self.assertEqual(len(by_id), len(DCC_CATALOG))
        blender_info = by_id["blender"]
        if shutil.which("blender") or blender_locator.find_blender(refresh=True):
            self.assertTrue(blender_info["installed"])
            self.assertIsNotNone(blender_info["binary_path"])
            self.assertTrue(Path(blender_info["binary_path"]).is_file())
            self.assertIsNotNone(blender_info["version"])

    def test_blender_locator_discovers_aurora_dcc_apps_without_changing_priorities(self) -> None:
        fake_home = self.root / "home"
        fake_home.mkdir()
        dcc_blender = fake_home / ".local" / "share" / "auroraia" / "dcc_apps" / "blender" / "blender-5.2.0" / ("blender.exe" if os.name == "nt" else "blender")
        dcc_blender.parent.mkdir(parents=True)
        dcc_blender.write_text("#!/bin/sh\necho Blender 5.2.0\n", encoding="utf-8")
        dcc_blender.chmod(0o755)

        empty_env = {
            k: v for k, v in os.environ.items()
            if k not in blender_locator.ENV_VARS and k not in ("OneDrive", "OneDriveConsumer", "XDG_CONFIG_HOME")
        }
        empty_env["HOME"] = str(fake_home)
        empty_env["PATH"] = str(self.root / "empty-path")
        with patch.dict(os.environ, empty_env, clear=True), \
             patch.object(blender_locator, "APP_ROOT", self.root / "no-bundled"), \
             patch.object(Path, "home", classmethod(lambda cls: fake_home)), \
             patch.object(blender_locator, "_standard_installs", lambda: []):
            blender_locator._cached.cache_clear()
            path, origin = blender_locator.locate()
            self.assertEqual(path, str(dcc_blender))
            self.assertIn("dcc_apps", origin)

            # Desktop priority remains ahead of dcc_apps if present
            desk = fake_home / "Desktop"
            desk.mkdir()
            desk_blender = desk / "blender-4.5.0" / ("blender.exe" if os.name == "nt" else "blender")
            desk_blender.parent.mkdir(parents=True)
            desk_blender.write_text("#!/bin/sh\necho Blender 4.5.0\n", encoding="utf-8")
            desk_blender.chmod(0o755)
            path2, origin2 = blender_locator.locate()
            self.assertEqual(path2, str(desk_blender))
            self.assertIn("bureau", origin2)
            blender_locator._cached.cache_clear()

    def test_deploy_unity_unreal_fusion360_blender_godot_freecad_connectors(self) -> None:
        unity_proj = self.root / "unity_proj"
        unity_res = self.mgr.install_app("unity", connector_only=True, project_path=unity_proj)
        self.assertTrue(unity_res["ok"])
        self.assertEqual(unity_res["install_mode"], "connector_only")
        unity_cs = unity_proj / "Assets" / "Editor" / "AuroraUnityBridge.cs"
        self.assertTrue(unity_cs.is_file())
        cs_text = unity_cs.read_text(encoding="utf-8")
        self.assertIn("AuroraUnityBridge.RunTask", cs_text)
        self.assertIn("ModelImporterAnimationType.Human", cs_text)
        self.assertIn("HttpListener", cs_text)

        unreal_proj = self.root / "unreal_proj"
        unreal_res = self.mgr.install_app("unreal", connector_only=True, project_path=unreal_proj)
        self.assertTrue(unreal_res["ok"])
        unreal_py = unreal_proj / "Content" / "Python" / "aurora_unreal_bridge.py"
        self.assertTrue(unreal_py.is_file())
        unreal_src = unreal_py.read_text(encoding="utf-8")
        ast.parse(unreal_src)
        self.assertIn("import_skeletal", unreal_src)
        self.assertIn("AssetImportTask", unreal_src)

        fusion_proj = self.root / "fusion_proj"
        fusion_res = self.mgr.install_app("fusion360", connector_only=True, project_path=fusion_proj)
        self.assertTrue(fusion_res["ok"])
        fusion_py = fusion_proj / "AuroraFusionBridge" / "AuroraFusionBridge.py"
        fusion_mf = fusion_proj / "AuroraFusionBridge" / "AuroraFusionBridge.manifest"
        self.assertTrue(fusion_py.is_file())
        self.assertTrue(fusion_mf.is_file())
        ast.parse(fusion_py.read_text(encoding="utf-8"))
        mf_data = json.loads(fusion_mf.read_text(encoding="utf-8"))
        self.assertEqual(mf_data["autodeskProduct"], "Fusion")
        self.assertEqual(mf_data["type"], "addin")
        self.assertIn("adsk.fusion", fusion_py.read_text(encoding="utf-8"))

        # Check honest status when proprietary vendor engine binary is missing
        # (the vendor binary may sit at a standard install path outside PATH, e.g. Unity Hub on
        # GitHub's Windows runners: ask the manager's own locator, not shutil.which)
        catalog = self.mgr.get_catalog()
        for app_id, res in (("unity", unity_res), ("fusion360", fusion_res)):
            binary, _ = self.mgr._locate_app_binary(app_id, catalog[app_id])
            if binary is None:
                self.assertEqual(res["engine_binary_status"], "not_installed_requires_vendor_hub")
            else:
                self.assertEqual(res["engine_binary_status"], "installed")

        # Also validate Blender, Godot & FreeCAD generated connector syntax
        bl_conn = self.mgr.deploy_connector("blender", project_path=self.root / "bl_proj")
        ast.parse(Path(bl_conn["deployed_files"][0]).read_text(encoding="utf-8"))
        fc_conn = self.mgr.deploy_connector("freecad", project_path=self.root / "fc_proj")
        ast.parse(Path(fc_conn["deployed_files"][0]).read_text(encoding="utf-8"))
        gd_conn = self.mgr.deploy_connector("godot", project_path=self.root / "gd_proj")
        self.assertTrue(Path(gd_conn["deployed_files"][0]).is_file())
        gd_script = Path(gd_conn["deployed_files"][1]).read_text(encoding="utf-8")
        self.assertIn("Skeleton3D", gd_script)
        self.assertIn("AnimationPlayer", gd_script)
        self.assertIn("skeleton3d", self.mgr.get_catalog()["godot"]["capabilities"])

    def test_custom_app_install_execute_uninstall_and_security_guards(self) -> None:
        reg = self.mgr.register_custom_app(
            "portable_cad",
            label="Portable CAD Fixture",
            binaries=["portable_cad"],
            cli_template=["{binary}", "{input_path}"],
            install_spec={"portable_supported": True, "archive_type": "tar.gz", "symlink_name": "portable_cad"},
        )
        self.assertTrue(reg["ok"])
        self.assertTrue(self.mgr.custom_adapters_path.is_file())

        # Anti-path-traversal checks
        evil_tar = self.root / "evil.tar.gz"
        _make_traversal_tar_gz(evil_tar)
        with self.assertRaisesRegex(ValueError, "traversal"):
            self.mgr.install_app("portable_cad", archive_path=evil_tar)

        evil_zip = self.root / "evil.zip"
        _make_traversal_zip(evil_zip)
        with self.assertRaisesRegex(ValueError, "traversal"):
            self.mgr.install_app("portable_cad", archive_path=evil_zip)

        # Valid portable archive + SHA-256 verification
        good_tar = self.root / "portable_cad-2.4.1.tar.gz"
        digest = _make_portable_tar_gz(good_tar, "portable_cad-2.4.1/portable_cad", "2.4.1")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.mgr.install_app("portable_cad", archive_path=good_tar, expected_sha256="0" * 64)

        if os.name == "nt":
            # Traversal and SHA-256 guards above ran; the rest runs the fixture, a /bin/sh script
            # exposed through a symlink in the user bin dir: a POSIX install layout.
            self.skipTest("portable fixture is a /bin/sh script linked into ~/.local/bin (POSIX only)")

        # Ephemeral execute: installs on the fly, runs real binary, then uninstalls cleanly
        exec_res = self.mgr.execute_task(
            "portable_cad",
            "probe_task",
            payload={"args_str": "hello-world"},
            ephemeral=True,
            keep_installed=False,
            install_kwargs={"archive_path": str(good_tar), "expected_sha256": digest},
            mission_id="mis_ephemeral",
        )
        self.assertTrue(exec_res["ok"], exec_res)
        self.assertIn("EXECUTED:hello-world", exec_res.get("stdout", ""))
        self.assertTrue(exec_res["ephemeral_lifecycle"]["installed_during_task"])
        self.assertTrue(exec_res["ephemeral_lifecycle"]["uninstalled_after"])
        self.assertFalse((self.apps_root / "portable_cad").exists())
        self.assertFalse((self.bin_dir / "portable_cad").exists())

        # Persistent user-space install then explicit uninstall
        inst = self.mgr.install_app("portable_cad", archive_path=good_tar, expected_sha256=digest, mission_id="mis_persist")
        self.assertTrue(inst["ok"])
        self.assertEqual(inst["version"], "2.4.1")
        self.assertTrue((self.bin_dir / "portable_cad").is_symlink())
        manifest = self.mgr.read_install_manifest("portable_cad")
        self.assertIsNotNone(manifest)
        self.assertTrue(manifest["managed_by_aurora"])

        uninst = self.mgr.uninstall_app("portable_cad", mission_id="mis_persist")
        self.assertTrue(uninst["ok"])
        self.assertTrue(uninst["verified_removed"])
        self.assertFalse((self.apps_root / "portable_cad").exists())

    def test_refuses_to_uninstall_unmanaged_external_binary(self) -> None:
        ext_bin = self.bin_dir / "openscad"
        ext_bin.parent.mkdir(parents=True, exist_ok=True)
        ext_bin.write_text("#!/bin/sh\necho OpenSCAD 2021.01\n", encoding="utf-8")
        ext_bin.chmod(ext_bin.stat().st_mode | stat.S_IXUSR)

        res = self.mgr.uninstall_app("openscad")
        self.assertFalse(res["ok"])
        self.assertTrue(res["refused"])
        self.assertTrue(ext_bin.exists())

    def test_sha256_audit_chain_and_user_traceability_summary(self) -> None:
        empty_summary = self.mgr.format_user_traceability_summary(mission_id="mis_none")
        self.assertFalse(empty_summary["used_any"])
        self.assertIn("Aucune application externe tierce mobilisée", empty_summary["message_fr"])

        # Discovery alone is passive, not reported as external app usage
        self.mgr.discover_all(fast=True, record_audit=True, mission_id="mis_passive")
        passive_summary = self.mgr.format_user_traceability_summary(mission_id="mis_passive")
        self.assertFalse(passive_summary["used_any"])

        record_dcc_usage(
            "blender",
            "rigging squelettique glTF",
            version="5.1.1",
            binary_path="/home/juan/.local/bin/blender",
            mission_id="mis_trace",
            workspace=self.workspace,
            audit_log_path=self.mgr.audit_log_path,
        )
        self.mgr.deploy_connector("unity", project_path=self.root / "uproj", mission_id="mis_trace")

        chain = self.mgr.verify_audit_chain()
        self.assertTrue(chain["valid"], chain)
        self.assertGreaterEqual(chain["count"], 3)

        summary = self.mgr.format_user_traceability_summary(mission_id="mis_trace")
        self.assertTrue(summary["used_any"])
        self.assertIn("Blender 3D 5.1.1", summary["message_fr"])
        self.assertIn("rigging squelettique glTF", summary["message_fr"])
        self.assertIn("Unity Engine & Hub", summary["message_fr"])

        # Tamper detection on dcc_audit.jsonl
        raw = self.mgr.audit_log_path.read_text(encoding="utf-8")
        tampered = raw.replace("rigging squelettique glTF", "tampered action")
        self.mgr.audit_log_path.write_text(tampered, encoding="utf-8")
        bad_chain = self.mgr.verify_audit_chain()
        self.assertFalse(bad_chain["valid"])
        self.assertTrue(any("tamper" in err for err in bad_chain["errors"]))

    def test_flask_dcc_blueprint_routes(self) -> None:
        app = Flask(__name__)
        app.config["TESTING"] = True
        app.config["DCC_BRIDGE_MANAGER"] = self.mgr
        app.register_blueprint(dcc_bp)
        client = app.test_client()

        r_cat = client.get("/api/dcc/catalog")
        self.assertEqual(r_cat.status_code, 200)
        self.assertGreaterEqual(r_cat.get_json()["count"], 12)

        r_status = client.get("/api/dcc/status?fast=1")
        self.assertEqual(r_status.status_code, 200)
        self.assertTrue(r_status.get_json()["ok"])

        r_disc = client.post("/api/dcc/discover", json={"fast": True, "record_audit": True})
        self.assertEqual(r_disc.status_code, 200)
        self.assertTrue(r_disc.get_json()["ok"])

        proj = self.workspace / "unity_proj"
        r_conn = client.post("/api/dcc/connect", json={"app_id": "unity", "project_path": str(proj), "mission_id": "mis_api"})
        self.assertEqual(r_conn.status_code, 200)
        self.assertTrue(r_conn.get_json()["ok"])

        r_un = client.post("/api/dcc/uninstall", json={"app_id": "openscad"})
        self.assertEqual(r_un.status_code, 403)
        self.assertTrue(r_un.get_json()["refused"])

        r_audit = client.get("/api/dcc/audit?mission_id=mis_api")
        self.assertEqual(r_audit.status_code, 200)
        audit_json = r_audit.get_json()
        self.assertTrue(audit_json["chain_valid"])
        self.assertTrue(audit_json["summary"]["used_any"])

    def test_hardware_runtime_inspect_includes_non_blocking_dcc_summary(self) -> None:
        from unittest.mock import MagicMock
        fake_bridge = MagicMock()
        fake_bridge.WORKSPACE = str(APP_DIR)
        fake_bridge.OLLAMA_URL = "http://127.0.0.1:1"
        fake_bridge.COMFYUI_URL = "http://127.0.0.1:1"
        fake_bridge.COMFYUI_PORT = 8188
        fake_bridge.COMFYUI_PATH = None
        fake_bridge._comfyui_is_ready.return_value = False
        fake_bridge._comfyui_process = None
        fake_bridge.sortie_module = MagicMock()
        fake_bridge._proxy = MagicMock()
        fake_bridge._clean_headers = MagicMock()
        with patch.dict(sys.modules, {"bridge_server": fake_bridge}):
            import importlib
            hw_mod = importlib.import_module("routes.hardware_bp_routes")
            hw_app = Flask(__name__)
            hw_app.register_blueprint(hw_mod.hardware_bp)
            client = hw_app.test_client()
            resp = client.get("/api/runtime/inspect")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsInstance(data, list)
        dcc_entry = next((item for item in data if item.get("id") == "dcc"), None)
        self.assertIsNotNone(dcc_entry)
        self.assertIn("dcc", dcc_entry)
        self.assertGreaterEqual(dcc_entry["dcc"]["total_catalog"], 12)


class DCCMissionToolIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_mission_agent_dcc_bridge_tool_and_traceability(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir, \
             patch.dict(os.environ, {"AURORA_DATA_DIR": str(Path(tmp_dir) / "runtime"), "AURORA_DCC_APPS_DIR": str(Path(tmp_dir) / "apps"), "AURORA_DCC_BIN_DIR": str(Path(tmp_dir) / "bin")}):
            ws = Path(tmp_dir) / "ws"
            ws.mkdir()
            agent = AutonomousMissionAgent("mis_dcc_tool", "Deploy Unity bridge", str(ws), "fixture:local", "AUTONOMOUS")
            agent._emit = AsyncMock()
            agent._plan({"steps": ["Deploy bridge"], "criteria": ["Bridge deployed"]})

            res = await agent.tools.execute(
                "dcc_bridge",
                {"action": "connect", "app_id": "unity", "project_path": "unity_proj"},
            )
            self.assertTrue(res["ok"])
            self.assertTrue((ws / "unity_proj" / "Assets" / "Editor" / "AuroraUnityBridge.cs").is_file())
            trace = agent._collect_dcc_traceability()
            self.assertTrue(trace["used_any"])
            self.assertIn("Unity Engine & Hub", trace["message_fr"])

            # SAFE mode blocks dcc_bridge execution
            agent.permissions = "SAFE"
            with self.assertRaises(PermissionError):
                await agent.tools.execute("dcc_bridge", {"action": "discover"})


if __name__ == "__main__":
    unittest.main()
