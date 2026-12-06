#!/usr/bin/env python3
"""Pont Universel Applications DCC / Moteurs 3D & Cycle de Vie Autonome.

Architecture sans hardcoding :
  - Catalogue extensible multi-OS (`DCC_CATALOG` + `.aurora/dcc_custom_adapters.json`
    via `register_custom_app`).
  - Découverte réelle des binaires, projets, addons et ports live HTTP/TCP.
  - Génération et déploiement d'adaptateurs natifs complets (Blender live addon,
    Unity C# Editor Bridge, Unreal Python Bridge, Fusion 360 Add-In, FreeCAD
    macro, Godot 4 plugin, Maya/Cinema4D/Krita).
  - Installation & désinstallation autonomes confinées à l'espace utilisateur
    (`~/.local/share/auroraia/dcc_apps/<app_id>/` + `~/.local/bin/`) avec
    extraction anti-path-traversal, vérification SHA-256 et manifeste atomique
    `install_manifest.json` (`managed_by_aurora: true`).
  - Refus strict de désinstaller tout binaire système/existant non géré par Aurora.
  - Journal d'audit cryptographique chaîné SHA-256 (`dcc_audit.jsonl`) +
    `record_dcc_usage()` utilisable en 1 ligne depuis n'importe quel module +
    `format_user_traceability_summary()` pour une traçabilité transparente.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from typing import Any
from urllib.parse import unquote, urlparse
from urllib.request import Request, urlopen
import zipfile

try:
    from blender_locator import locate as _locate_blender_tuple
except ImportError:
    _locate_blender_tuple = None


_APP_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_VERSION_RE = re.compile(r"(\d+\.\d+(?:\.\d+)?)")
_GENESIS_SHA256 = "0" * 64
_DEFAULT_CONNECT_TIMEOUT = 0.15
_AUDIT_LOCKS: dict[str, threading.Lock] = {}
_AUDIT_LOCKS_GUARD = threading.Lock()


def _get_lock(key: str) -> threading.Lock:
    with _AUDIT_LOCKS_GUARD:
        lock = _AUDIT_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _AUDIT_LOCKS[key] = lock
        return lock


@contextmanager
def _file_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    tlock = _get_lock(str(lock_path.resolve()))
    with tlock:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if os.name == "nt":
                import msvcrt
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"\0")
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        tmp_path.replace(path)
    finally:
        tmp_path.unlink(missing_ok=True)


def _atomic_write_json(path: Path, data: Any) -> None:
    _atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _is_exe(path: Path) -> bool:
    try:
        if not path.is_file():
            return False
        if os.name == "nt":
            return path.suffix.lower() in {".exe", ".bat", ".cmd", ".com"}
        return os.access(path, os.X_OK)
    except OSError:
        return False


def _probe_tcp(host: str, port: int, timeout: float = _DEFAULT_CONNECT_TIMEOUT) -> bool:
    if not port or port <= 0 or port > 65535:
        return False
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _probe_http_health(host: str, port: int, path: str = "/health", timeout: float = 0.25) -> dict[str, Any] | None:
    if not _probe_tcp(host, port, timeout=min(timeout, _DEFAULT_CONNECT_TIMEOUT)):
        return None
    url = f"http://{host}:{int(port)}{path}"
    try:
        req = Request(url, method="GET")
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read(65536).decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw)
                return parsed if isinstance(parsed, dict) else {"status": resp.status, "raw": raw[:300]}
            except ValueError:
                return {"status": resp.status, "raw": raw[:300]}
    except Exception:
        return {"tcp_open": True}


# =============================================================================
#  Générateurs d'adaptateurs / plugins natifs pour chaque DCC & Moteur 3D
# =============================================================================

def render_blender_live_addon(*, port: int = 30111) -> str:
    """Génère un addon Blender complet exposant un bridge HTTP JSON-RPC local."""
    return f'''bl_info = {{
    "name": "AuroraIA Live DCC Bridge",
    "author": "AuroraIA",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Aurora",
    "description": "Pont HTTP/JSON-RPC local pour modélisation, rigging, matériaux PBR et export glTF/FBX/USD.",
    "category": "Import-Export",
}}

import json
import os
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import bpy
except ImportError:
    bpy = None

_TASK_QUEUE = queue.Queue()
_SERVER = None
_SERVER_THREAD = None
DEFAULT_PORT = int(os.environ.get("AURORA_BLENDER_BRIDGE_PORT", "{int(port)}"))


def _execute_bpy_action(payload):
    if bpy is None:
        return {{"ok": False, "error": "bpy unavailable outside Blender"}}
    action = str(payload.get("action") or payload.get("task") or "scene_info").strip().lower()
    if action == "scene_info":
        objs = [{{"name": o.name, "type": o.type}} for o in bpy.data.objects]
        return {{"ok": True, "action": action, "object_count": len(objs), "objects": objs[:64]}}
    if action == "import_model":
        src = str(payload.get("input_path") or payload.get("path") or "")
        ext = Path(src).suffix.lower()
        if ext in {{".glb", ".gltf"}}:
            bpy.ops.import_scene.gltf(filepath=src)
        elif ext == ".fbx":
            bpy.ops.import_scene.fbx(filepath=src)
        elif ext == ".obj":
            bpy.ops.wm.obj_import(filepath=src)
        elif ext in {{".usd", ".usda", ".usdc", ".usdz"}}:
            bpy.ops.wm.usd_import(filepath=src)
        else:
            return {{"ok": False, "error": "Unsupported import extension: " + ext}}
        return {{"ok": True, "action": action, "imported": src, "object_count": len(bpy.data.objects)}}
    if action == "export_model":
        dst = str(payload.get("output_path") or payload.get("path") or "")
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        ext = Path(dst).suffix.lower()
        if ext in {{".glb", ".gltf"}}:
            fmt = "GLB" if ext == ".glb" else "GLTF_SEPARATE"
            bpy.ops.export_scene.gltf(filepath=dst, export_format=fmt)
        elif ext == ".fbx":
            bpy.ops.export_scene.fbx(filepath=dst)
        elif ext == ".obj":
            bpy.ops.wm.obj_export(filepath=dst)
        elif ext in {{".usd", ".usda", ".usdc"}}:
            bpy.ops.wm.usd_export(filepath=dst)
        else:
            return {{"ok": False, "error": "Unsupported export extension: " + ext}}
        return {{"ok": True, "action": action, "exported": dst}}
    return {{"ok": False, "error": "Unknown action: " + action}}


def _process_queue_timer():
    while not _TASK_QUEUE.empty():
        payload, evt, box = _TASK_QUEUE.get_nowait()
        try:
            box["result"] = _execute_bpy_action(payload)
        except Exception as exc:
            box["result"] = {{"ok": False, "error": str(exc)}}
        finally:
            evt.set()
    return 0.05


class _AuroraBlenderHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _send(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            ver = ".".join(str(x) for x in bpy.app.version) if bpy else "offline"
            self._send(200, {{"ok": True, "app": "blender", "version": ver}})
            return
        self._send(404, {{"ok": False, "error": "not found"}})

    def do_POST(self):
        if self.path != "/execute":
            self._send(404, {{"ok": False, "error": "not found"}})
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(min(length, 4 * 1024 * 1024))
        try:
            payload = json.loads(raw.decode("utf-8") or "{{}}")
        except ValueError as exc:
            self._send(400, {{"ok": False, "error": str(exc)}})
            return
        evt = threading.Event()
        box = {{}}
        _TASK_QUEUE.put((payload, evt, box))
        if not evt.wait(timeout=120.0):
            self._send(504, {{"ok": False, "error": "Blender main-thread execution timeout"}})
            return
        res = box.get("result") or {{"ok": False, "error": "No result"}}
        self._send(200 if res.get("ok") else 400, res)


def start_bridge_server(port=DEFAULT_PORT):
    global _SERVER, _SERVER_THREAD
    if _SERVER is not None:
        return port
    _SERVER = ThreadingHTTPServer(("127.0.0.1", int(port)), _AuroraBlenderHandler)
    _SERVER_THREAD = threading.Thread(target=_SERVER.serve_forever, daemon=True)
    _SERVER_THREAD.start()
    if bpy is not None and not bpy.app.timers.is_registered(_process_queue_timer):
        bpy.app.timers.register(_process_queue_timer, persistent=True)
    return port


def stop_bridge_server():
    global _SERVER, _SERVER_THREAD
    if bpy is not None and bpy.app.timers.is_registered(_process_queue_timer):
        bpy.app.timers.unregister(_process_queue_timer)
    if _SERVER is not None:
        _SERVER.shutdown()
        _SERVER.server_close()
        _SERVER = None
        _SERVER_THREAD = None


def register():
    start_bridge_server()


def unregister():
    stop_bridge_server()
'''


def render_unity_editor_bridge_cs(*, port: int = 30112) -> str:
    """Génère le script Editor C# complet `Assets/Editor/AuroraUnityBridge.cs`."""
    template = r'''using System;
using System.Collections.Concurrent;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;
using UnityEditor;
using UnityEngine;

namespace AuroraIA.Bridge
{
    [Serializable]
    public class AuroraUnityTask
    {
        public string action = "import_model";
        public string assetPath = "";
        public string destinationFolder = "Assets/AuroraImports";
        public string rigType = "Humanoid";
        public bool createPrefab = true;
        public string prefabName = "";
    }

    [InitializeOnLoad]
    public static class AuroraUnityBridge
    {
        private static readonly ConcurrentQueue<Action> MainThreadQueue = new ConcurrentQueue<Action>();
        private static HttpListener _listener;
        private static Thread _listenerThread;
        private static volatile bool _running;
        private const int DefaultPort = __AURORA_UNITY_PORT__;

        static AuroraUnityBridge()
        {
            EditorApplication.update += DrainMainThreadQueue;
            if (Environment.GetEnvironmentVariable("AURORA_UNITY_AUTOSTART") == "1")
            {
                StartLiveBridge();
            }
        }

        [MenuItem("Aurora/Bridge/Start Live Listener")]
        public static void StartLiveBridge()
        {
            if (_running) return;
            string portEnv = Environment.GetEnvironmentVariable("AURORA_UNITY_BRIDGE_PORT");
            int port = int.TryParse(portEnv, out int parsed) ? parsed : DefaultPort;
            _listener = new HttpListener();
            _listener.Prefixes.Add($"http://127.0.0.1:{port}/");
            _listener.Start();
            _running = true;
            _listenerThread = new Thread(ListenLoop) { IsBackground = true };
            _listenerThread.Start();
            Debug.Log($"[AuroraUnityBridge] Listening on http://127.0.0.1:{port}/");
        }

        [MenuItem("Aurora/Bridge/Stop Live Listener")]
        public static void StopLiveBridge()
        {
            _running = false;
            try { _listener?.Stop(); _listener?.Close(); } catch { }
            _listener = null;
        }

        public static void RunTask()
        {
            string taskPath = GetArgValue("-auroraTask") ?? Environment.GetEnvironmentVariable("AURORA_UNITY_TASK_JSON");
            if (string.IsNullOrEmpty(taskPath) || !File.Exists(taskPath))
            {
                Debug.LogError("[AuroraUnityBridge] Missing -auroraTask or AURORA_UNITY_TASK_JSON file.");
                return;
            }
            string json = File.ReadAllText(taskPath, Encoding.UTF8);
            AuroraUnityTask task = JsonUtility.FromJson<AuroraUnityTask>(json);
            string result = ExecuteTaskOnMainThread(task);
            Debug.Log("[AuroraUnityBridge] Task completed: " + result);
            AssetDatabase.SaveAssets();
        }

        private static string GetArgValue(string flag)
        {
            string[] args = Environment.GetCommandLineArgs();
            for (int i = 0; i < args.Length - 1; i++)
            {
                if (string.Equals(args[i], flag, StringComparison.OrdinalIgnoreCase))
                    return args[i + 1];
            }
            return null;
        }

        private static void DrainMainThreadQueue()
        {
            while (MainThreadQueue.TryDequeue(out Action work))
            {
                try { work?.Invoke(); } catch (Exception ex) { Debug.LogException(ex); }
            }
        }

        private static void ListenLoop()
        {
            while (_running && _listener != null && _listener.IsListening)
            {
                try
                {
                    HttpListenerContext ctx = _listener.GetContext();
                    HandleRequest(ctx);
                }
                catch (HttpListenerException) { break; }
                catch (Exception ex) { Debug.LogWarning("[AuroraUnityBridge] Listener error: " + ex.Message); }
            }
        }

        private static void HandleRequest(HttpListenerContext ctx)
        {
            string path = ctx.Request.Url.AbsolutePath;
            if (ctx.Request.HttpMethod == "GET" && path == "/health")
            {
                WriteJson(ctx.Response, 200, $"{{\"ok\":true,\"app\":\"unity\",\"version\":\"{EscapeJson(Application.unityVersion)}\"}}");
                return;
            }
            if (ctx.Request.HttpMethod == "POST" && path == "/execute")
            {
                using (var reader = new StreamReader(ctx.Request.InputStream, Encoding.UTF8))
                {
                    string body = reader.ReadToEnd();
                    AuroraUnityTask task = JsonUtility.FromJson<AuroraUnityTask>(body);
                    string output = null;
                    ManualResetEventSlim done = new ManualResetEventSlim(false);
                    MainThreadQueue.Enqueue(() =>
                    {
                        try { output = ExecuteTaskOnMainThread(task); }
                        catch (Exception ex) { output = $"{{\"ok\":false,\"error\":\"{EscapeJson(ex.Message)}\"}}"; }
                        finally { done.Set(); }
                    });
                    done.Wait(TimeSpan.FromSeconds(120));
                    WriteJson(ctx.Response, 200, output ?? "{\"ok\":false,\"error\":\"timeout\"}");
                    return;
                }
            }
            WriteJson(ctx.Response, 404, "{\"ok\":false,\"error\":\"not_found\"}");
        }

        private static string ExecuteTaskOnMainThread(AuroraUnityTask task)
        {
            if (task == null) return "{\"ok\":false,\"error\":\"null_task\"}";
            if (task.action == "scene_info")
            {
                return $"{{\"ok\":true,\"productName\":\"{EscapeJson(Application.productName)}\",\"unityVersion\":\"{EscapeJson(Application.unityVersion)}\"}}";
            }
            if (string.IsNullOrEmpty(task.assetPath) || !File.Exists(task.assetPath))
            {
                return $"{{\"ok\":false,\"error\":\"Source asset missing: {EscapeJson(task.assetPath)}\"}}";
            }
            string destFolder = string.IsNullOrEmpty(task.destinationFolder) ? "Assets/AuroraImports" : task.destinationFolder;
            Directory.CreateDirectory(destFolder);
            string fileName = Path.GetFileName(task.assetPath);
            string projectAssetPath = Path.Combine(destFolder, fileName).Replace("\\", "/");
            File.Copy(task.assetPath, projectAssetPath, true);
            AssetDatabase.ImportAsset(projectAssetPath, ImportAssetOptions.ForceUpdate);

            ModelImporter importer = AssetImporter.GetAtPath(projectAssetPath) as ModelImporter;
            if (importer != null)
            {
                importer.animationType = string.Equals(task.rigType, "Humanoid", StringComparison.OrdinalIgnoreCase)
                    ? ModelImporterAnimationType.Human
                    : ModelImporterAnimationType.Generic;
                importer.importAnimation = true;
                importer.materialImportMode = ModelImporterMaterialImportMode.ImportViaMaterialDescription;
                importer.SaveAndReimport();
            }

            if (task.createPrefab)
            {
                GameObject modelObj = AssetDatabase.LoadAssetAtPath<GameObject>(projectAssetPath);
                if (modelObj != null)
                {
                    GameObject instance = (GameObject)PrefabUtility.InstantiatePrefab(modelObj);
                    string pName = string.IsNullOrEmpty(task.prefabName) ? Path.GetFileNameWithoutExtension(fileName) : task.prefabName;
                    string prefabPath = Path.Combine(destFolder, pName + ".prefab").Replace("\\", "/");
                    PrefabUtility.SaveAsPrefabAsset(instance, prefabPath);
                    UnityEngine.Object.DestroyImmediate(instance);
                }
            }
            AssetDatabase.Refresh();
            return $"{{\"ok\":true,\"importedAsset\":\"{EscapeJson(projectAssetPath)}\",\"rigType\":\"{EscapeJson(task.rigType)}\"}}";
        }

        private static void WriteJson(HttpListenerResponse response, int statusCode, string json)
        {
            byte[] buf = Encoding.UTF8.GetBytes(json);
            response.StatusCode = statusCode;
            response.ContentType = "application/json";
            response.ContentLength64 = buf.Length;
            response.OutputStream.Write(buf, 0, buf.Length);
            response.OutputStream.Close();
        }

        private static string EscapeJson(string s)
        {
            return string.IsNullOrEmpty(s) ? "" : s.Replace("\\", "\\\\").Replace("\"", "\\\"");
        }
    }
}

public static class AuroraUnityBridge
{
    public static void RunTask() => AuroraIA.Bridge.AuroraUnityBridge.RunTask();
    public static void StartLiveBridge() => AuroraIA.Bridge.AuroraUnityBridge.StartLiveBridge();
    public static void StopLiveBridge() => AuroraIA.Bridge.AuroraUnityBridge.StopLiveBridge();
}
'''
    return template.replace("__AURORA_UNITY_PORT__", str(int(port)))


def render_unreal_python_bridge(*, remote_port: int = 30010, bridge_port: int = 30113) -> str:
    """Génère le module Python UE5 `Content/Python/aurora_unreal_bridge.py`."""
    return f'''"""AuroraIA Unreal Engine 5 Python Bridge (Content/Python/aurora_unreal_bridge.py).

Pilotable via :
  - CLI headless : UnrealEditor-Cmd <Project.uproject> -run=pythonscript -script=aurora_unreal_bridge.py
  - Remote Control HTTP (:30010) ou listener JSON local (:30113).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

try:
    import unreal
except ImportError:
    unreal = None

REMOTE_CONTROL_PORT = int(os.environ.get("AURORA_UNREAL_REMOTE_PORT", "{int(remote_port)}"))
AURORA_BRIDGE_PORT = int(os.environ.get("AURORA_UNREAL_BRIDGE_PORT", "{int(bridge_port)}"))


def import_asset(
    source_path: str,
    destination_path: str = "/Game/AuroraImports",
    *,
    import_skeletal: bool = True,
    import_materials: bool = True,
    import_animations: bool = True,
) -> dict:
    """Importe un maillage .glb/.gltf/.fbx/.obj dans UE5 via AssetTools / Interchange."""
    if unreal is None:
        return {{"ok": False, "error": "unreal module unavailable outside Unreal Editor"}}
    src = str(Path(source_path).expanduser().resolve())
    if not Path(src).is_file():
        return {{"ok": False, "error": "Source file not found: " + src}}

    task = unreal.AssetImportTask()
    task.set_editor_property("filename", src)
    task.set_editor_property("destination_path", destination_path)
    task.set_editor_property("destination_name", Path(src).stem)
    task.set_editor_property("replace_existing", True)
    task.set_editor_property("automated", True)
    task.set_editor_property("save", True)

    ext = Path(src).suffix.lower()
    if ext == ".fbx":
        options = unreal.FbxImportUI()
        options.set_editor_property("import_mesh", True)
        options.set_editor_property("import_as_skeletal", bool(import_skeletal))
        options.set_editor_property("import_materials", bool(import_materials))
        options.set_editor_property("import_textures", bool(import_materials))
        options.set_editor_property("import_animations", bool(import_animations))
        if hasattr(options, "skeletal_mesh_import_data"):
            options.skeletal_mesh_import_data.set_editor_property("import_morph_targets", True)
        task.set_editor_property("options", options)
    elif ext in {{".glb", ".gltf"}} and hasattr(unreal, "InterchangeGenericAssetsPipeline"):
        pipeline = unreal.InterchangeGenericAssetsPipeline()
        if hasattr(pipeline, "mesh_pipeline"):
            pipeline.mesh_pipeline.set_editor_property("skeletal_mesh_import_type", unreal.InterchangeSkeletalMeshContentType.ALL if import_skeletal else unreal.InterchangeSkeletalMeshContentType.GEOMETRY)
        task.set_editor_property("options", pipeline)

    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    asset_tools.import_asset_tasks([task])
    imported = list(task.get_editor_property("imported_object_paths") or [])
    return {{
        "ok": bool(imported),
        "source": src,
        "destination_path": destination_path,
        "import_skeletal": bool(import_skeletal),
        "imported_objects": [str(obj) for obj in imported],
    }}


def run_task_file(task_json_path: str | None = None) -> dict:
    path = task_json_path or os.environ.get("AURORA_UNREAL_TASK_JSON", "")
    if not path or not Path(path).is_file():
        return {{"ok": False, "error": "Missing AURORA_UNREAL_TASK_JSON"}}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    action = str(data.get("action") or "import_asset")
    if action == "import_asset":
        return import_asset(
            data.get("input_path") or data.get("source_path") or "",
            destination_path=data.get("destination_path") or "/Game/AuroraImports",
            import_skeletal=bool(data.get("import_skeletal", True)),
            import_materials=bool(data.get("import_materials", True)),
            import_animations=bool(data.get("import_animations", True)),
        )
    return {{"ok": False, "error": "Unsupported Unreal action: " + action}}


if __name__ == "__main__":
    if os.environ.get("AURORA_UNREAL_TASK_JSON"):
        res = run_task_file()
        print(json.dumps(res, ensure_ascii=False))
'''


def render_fusion360_addin(*, port: int = 30114) -> tuple[str, str]:
    """Génère le couple (AuroraFusionBridge.py, AuroraFusionBridge.manifest) pour Fusion 360."""
    py_code = f'''"""AuroraIA Autodesk Fusion 360 Add-In (`AuroraFusionBridge.py`).

Expose un serveur HTTP local (127.0.0.1:{int(port)}) relayant les requêtes vers
le thread principal Fusion via `adsk.core.CustomEvent` pour créer des esquisses,
extrusions paramétriques et importer/exporter STEP, IGES, F3D, STL, OBJ.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import threading
import traceback

try:
    import adsk.core
    import adsk.fusion
except ImportError:
    adsk = None

_APP = None
_UI = None
_CUSTOM_EVENT = None
_EVENT_HANDLER = None
_HANDLERS = []
_HTTP_SERVER = None
_HTTP_THREAD = None
_TASK_QUEUE = queue.Queue()
_CUSTOM_EVENT_ID = "AuroraFusionBridgeExecuteEvent"
DEFAULT_PORT = int(os.environ.get("AURORA_FUSION_BRIDGE_PORT", "{int(port)}"))


def _execute_fusion_command(payload: dict) -> dict:
    if adsk is None or _APP is None:
        return {{"ok": False, "error": "adsk.core/adsk.fusion unavailable outside Fusion 360"}}
    design = adsk.fusion.Design.cast(_APP.activeProduct)
    if design is None:
        return {{"ok": False, "error": "No active Fusion design"}}
    root = design.rootComponent
    action = str(payload.get("action") or "health").strip().lower()

    if action in {{"health", "design_info"}}:
        return {{
            "ok": True,
            "app": "fusion360",
            "document": _APP.activeDocument.name if _APP.activeDocument else "",
            "bodies": root.bRepBodies.count,
            "sketches": root.sketches.count,
        }}

    if action == "create_parametric_extrude":
        width_cm = float(payload.get("width_mm", 40.0)) / 10.0
        height_cm = float(payload.get("height_mm", 40.0)) / 10.0
        depth_cm = float(payload.get("depth_mm", 15.0)) / 10.0
        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.sketchCurves.sketchLines.addTwoPointRectangle(
            adsk.core.Point3D.create(0, 0, 0),
            adsk.core.Point3D.create(width_cm, height_cm, 0),
        )
        prof = sketch.profiles.item(0)
        extrudes = root.features.extrudeFeatures
        ext_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        ext_input.setDistanceExtent(False, adsk.core.ValueInput.createByReal(depth_cm))
        feat = extrudes.add(ext_input)
        return {{"ok": True, "action": action, "feature_name": feat.name, "bodies": root.bRepBodies.count}}

    if action == "import_cad":
        src = str(payload.get("input_path") or payload.get("path") or "")
        if not Path(src).is_file():
            return {{"ok": False, "error": "File not found: " + src}}
        import_mgr = _APP.importManager
        ext = Path(src).suffix.lower()
        if ext in {{".step", ".stp"}}:
            opts = import_mgr.createSTEPImportOptions(src)
        elif ext in {{".iges", ".igs"}}:
            opts = import_mgr.createIGESImportOptions(src)
        elif ext == ".f3d":
            opts = import_mgr.createFusionArchiveImportOptions(src)
        elif ext == ".stl":
            mesh_bodies = root.meshBodies.add(src, adsk.fusion.MeshUnits.MillimeterMeshUnit)
            return {{"ok": True, "action": action, "imported": src, "mesh_count": mesh_bodies.count}}
        else:
            return {{"ok": False, "error": "Unsupported CAD import format: " + ext}}
        import_mgr.importToTarget(opts, root)
        return {{"ok": True, "action": action, "imported": src}}

    if action == "export_cad":
        dst = str(payload.get("output_path") or payload.get("path") or "")
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        export_mgr = design.exportManager
        ext = Path(dst).suffix.lower()
        if ext in {{".step", ".stp"}}:
            opts = export_mgr.createSTEPExportOptions(dst)
        elif ext in {{".iges", ".igs"}}:
            opts = export_mgr.createIGESExportOptions(dst)
        elif ext == ".f3d":
            opts = export_mgr.createFusionArchiveExportOptions(dst)
        elif ext == ".stl":
            opts = export_mgr.createSTLExportOptions(root, dst)
        elif ext == ".obj":
            opts = export_mgr.createOBJExportOptions(root, dst)
        else:
            return {{"ok": False, "error": "Unsupported CAD export format: " + ext}}
        ok = bool(export_mgr.execute(opts))
        return {{"ok": ok, "action": action, "exported": dst}}

    return {{"ok": False, "error": "Unknown Fusion 360 action: " + action}}


class _BridgeHTTPHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _send(self, code: int, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send(200, {{"ok": True, "app": "fusion360"}})
            return
        self._send(404, {{"ok": False, "error": "not_found"}})

    def do_POST(self):
        if self.path != "/execute":
            self._send(404, {{"ok": False, "error": "not_found"}})
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(min(length, 4 * 1024 * 1024))
        try:
            payload = json.loads(raw.decode("utf-8") or "{{}}")
        except ValueError as exc:
            self._send(400, {{"ok": False, "error": str(exc)}})
            return
        evt = threading.Event()
        box = {{}}
        _TASK_QUEUE.put((payload, evt, box))
        if _APP is not None:
            _APP.fireCustomEvent(_CUSTOM_EVENT_ID, "{{}}")
        if not evt.wait(timeout=120.0):
            self._send(504, {{"ok": False, "error": "Fusion 360 main-thread timeout"}})
            return
        res = box.get("result") or {{"ok": False, "error": "empty_result"}}
        self._send(200 if res.get("ok") else 400, res)


def run(context):
    global _APP, _UI, _CUSTOM_EVENT, _EVENT_HANDLER, _HTTP_SERVER, _HTTP_THREAD
    if adsk is None:
        return
    try:
        _APP = adsk.core.Application.get()
        _UI = _APP.userInterface
        _CUSTOM_EVENT = _APP.registerCustomEvent(_CUSTOM_EVENT_ID)

        class _Handler(adsk.core.CustomEventHandler):
            def notify(self, args):
                while not _TASK_QUEUE.empty():
                    payload, evt, box = _TASK_QUEUE.get_nowait()
                    try:
                        box["result"] = _execute_fusion_command(payload)
                    except Exception as exc:
                        box["result"] = {{"ok": False, "error": str(exc), "trace": traceback.format_exc()}}
                    finally:
                        evt.set()

        _EVENT_HANDLER = _Handler()
        _CUSTOM_EVENT.add(_EVENT_HANDLER)
        _HANDLERS.append(_EVENT_HANDLER)

        _HTTP_SERVER = ThreadingHTTPServer(("127.0.0.1", DEFAULT_PORT), _BridgeHTTPHandler)
        _HTTP_THREAD = threading.Thread(target=_HTTP_SERVER.serve_forever, daemon=True)
        _HTTP_THREAD.start()
    except Exception:
        if _UI:
            _UI.messageBox("AuroraFusionBridge failed:\\n" + traceback.format_exc())


def stop(context):
    global _HTTP_SERVER, _HTTP_THREAD, _CUSTOM_EVENT
    try:
        if _HTTP_SERVER is not None:
            _HTTP_SERVER.shutdown()
            _HTTP_SERVER.server_close()
            _HTTP_SERVER = None
            _HTTP_THREAD = None
        if _APP is not None and _CUSTOM_EVENT is not None:
            if _EVENT_HANDLER is not None:
                _CUSTOM_EVENT.remove(_EVENT_HANDLER)
            _APP.unregisterCustomEvent(_CUSTOM_EVENT_ID)
            _CUSTOM_EVENT = None
    except Exception:
        pass
'''
    manifest = json.dumps(
        {
            "autodeskProduct": "Fusion",
            "type": "addin",
            "id": "auroraia-fusion360-bridge-v1",
            "author": "AuroraIA",
            "description": {
                "": "AuroraIA local HTTP bridge for parametric CAD sketches, extrusions and STEP/IGES/F3D/STL/OBJ exchange."
            },
            "version": "1.0.0",
            "runOnStartup": True,
            "supportedOS": "windows|mac",
            "editEnabled": True,
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"
    return py_code, manifest


def render_freecad_bridge(*, port: int = 30116) -> str:
    """Génère le script/macro workbench `AuroraFreeCADBridge.py`."""
    return f'''"""AuroraIA FreeCAD OpenCASCADE Parametric Bridge (`AuroraFreeCADBridge.py`)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

try:
    import FreeCAD
    import Import
    import Mesh
    import Part
except ImportError:
    FreeCAD = None

DEFAULT_PORT = int(os.environ.get("AURORA_FREECAD_BRIDGE_PORT", "{int(port)}"))


def run_task(payload: dict) -> dict:
    if FreeCAD is None:
        return {{"ok": False, "error": "FreeCAD runtime unavailable"}}
    action = str(payload.get("action") or "convert").strip().lower()
    src = str(payload.get("input_path") or "")
    dst = str(payload.get("output_path") or "")
    doc = FreeCAD.newDocument("AuroraDCC")
    try:
        if action == "parametric_box":
            length = float(payload.get("length_mm", 50.0))
            width = float(payload.get("width_mm", 30.0))
            height = float(payload.get("height_mm", 20.0))
            shape = Part.makeBox(length, width, height)
            obj = doc.addObject("Part::Feature", "AuroraBox")
            obj.Shape = shape
            doc.recompute()
            if dst:
                Path(dst).parent.mkdir(parents=True, exist_ok=True)
                ext = Path(dst).suffix.lower()
                if ext in {{".step", ".stp", ".iges", ".igs", ".brep"}}:
                    Import.export([obj], dst)
                elif ext == ".stl":
                    Mesh.export([obj], dst)
                elif ext == ".fcstd":
                    doc.saveAs(dst)
            return {{"ok": True, "action": action, "output_path": dst}}

        if action == "convert":
            if not src or not Path(src).is_file():
                return {{"ok": False, "error": "Missing input_path"}}
            Import.insert(src, doc.Name)
            doc.recompute()
            if dst:
                Path(dst).parent.mkdir(parents=True, exist_ok=True)
                ext = Path(dst).suffix.lower()
                objs = list(doc.Objects)
                if ext in {{".step", ".stp", ".iges", ".igs", ".brep"}}:
                    Import.export(objs, dst)
                elif ext in {{".stl", ".obj"}}:
                    Mesh.export(objs, dst)
                elif ext == ".fcstd":
                    doc.saveAs(dst)
                else:
                    return {{"ok": False, "error": "Unsupported FreeCAD export: " + ext}}
            return {{"ok": True, "action": action, "input_path": src, "output_path": dst, "objects": len(doc.Objects)}}
        return {{"ok": False, "error": "Unknown FreeCAD action: " + action}}
    finally:
        FreeCAD.closeDocument(doc.Name)


if __name__ == "__main__":
    task_file = os.environ.get("AURORA_FREECAD_TASK_JSON", "")
    if not task_file and len(sys.argv) > 1:
        task_file = sys.argv[-1]
    if task_file and Path(task_file).is_file():
        data = json.loads(Path(task_file).read_text(encoding="utf-8"))
        print(json.dumps(run_task(data), ensure_ascii=False))
'''


def render_godot_plugin(*, port: int = 30117) -> tuple[str, str]:
    """Génère `addons/aurora_bridge/plugin.cfg` et `aurora_bridge.gd` pour Godot 4."""
    cfg = '''[plugin]

name="AuroraIA Godot 4 Bridge"
description="Import glTF/GLB avec Skeleton3D et AnimationPlayer depuis AuroraIA."
author="AuroraIA"
version="1.0.0"
script="aurora_bridge.gd"
'''
    gd = f'''@tool
extends EditorPlugin

var _server: TCPServer
var _port: int = {int(port)}

func _enter_tree() -> void:
\t_server = TCPServer.new()
\t_server.listen(_port, "127.0.0.1")

func _exit_tree() -> void:
\tif _server:
\t\t_server.stop()
\t\t_server = null

static func build_scene_from_gltf(gltf_path: String, tscn_path: String) -> Dictionary:
\tvar doc := GLTFDocument.new()
\tvar state := GLTFState.new()
\tvar err := doc.append_from_file(gltf_path, state)
\tif err != OK:
\t\treturn {{"ok": false, "error": "GLTF load error: " + str(err)}}
\tvar root := doc.generate_scene(state)
\tvar has_skeleton := root.find_children("*", "Skeleton3D", true, false).size() > 0
\tvar has_anim := root.find_children("*", "AnimationPlayer", true, false).size() > 0
\tvar packed := PackedScene.new()
\tpacked.pack(root)
\tvar save_err := ResourceSaver.save(packed, tscn_path)
\treturn {{"ok": save_err == OK, "tscn_path": tscn_path, "has_skeleton3d": has_skeleton, "has_animation_player": has_anim}}
'''
    return cfg, gd


def render_maya_bridge(*, port: int = 30115) -> str:
    """Génère `aurora_maya_bridge.py` utilisant `maya.cmds.commandPort`."""
    return f'''"""AuroraIA Autodesk Maya Bridge (`aurora_maya_bridge.py`)."""
from __future__ import annotations

import os

try:
    import maya.cmds as cmds
except ImportError:
    cmds = None

DEFAULT_PORT = int(os.environ.get("AURORA_MAYA_BRIDGE_PORT", "{int(port)}"))


def start_command_port(port: int = DEFAULT_PORT) -> dict:
    if cmds is None:
        return {{"ok": False, "error": "maya.cmds unavailable outside Maya"}}
    name = "127.0.0.1:" + str(int(port))
    if not cmds.commandPort(name, query=True):
        cmds.commandPort(name=name, sourceType="python")
    return {{"ok": True, "command_port": name}}
'''


def render_c4d_bridge(*, port: int = 30118) -> str:
    """Génère `aurora_c4d_bridge.py` pour Maxon Cinema 4D (`c4dpy`)."""
    return f'''"""AuroraIA Cinema 4D Bridge (`aurora_c4d_bridge.py`)."""
from __future__ import annotations

import os

try:
    import c4d
except ImportError:
    c4d = None

DEFAULT_PORT = int(os.environ.get("AURORA_C4D_BRIDGE_PORT", "{int(port)}"))


def inspect_active_document() -> dict:
    if c4d is None:
        return {{"ok": False, "error": "c4d module unavailable outside Cinema 4D"}}
    doc = c4d.documents.GetActiveDocument()
    return {{"ok": True, "document": doc.GetDocumentName() if doc else ""}}
'''


def render_krita_bridge() -> str:
    """Génère `aurora_krita_bridge.py` pour Krita textures/sprites."""
    return '''"""AuroraIA Krita Textures & Sprites Bridge (`aurora_krita_bridge.py`)."""
from __future__ import annotations

try:
    from krita import Krita
except ImportError:
    Krita = None


def active_document_info() -> dict:
    if Krita is None:
        return {"ok": False, "error": "Krita Python API unavailable outside Krita"}
    doc = Krita.instance().activeDocument()
    if doc is None:
        return {"ok": True, "active": False}
    return {"ok": True, "active": True, "name": doc.name(), "width": doc.width(), "height": doc.height()}
'''


# =============================================================================
#  Catalogue DCC Natif (multi-OS, extensible via .aurora/dcc_custom_adapters.json)
# =============================================================================

DCC_CATALOG: dict[str, dict[str, Any]] = {
    "blender": {
        "app_id": "blender",
        "label": "Blender 3D",
        "category": "3d_dcc",
        "license_type": "open_source",
        "requires_vendor_hub": False,
        "binaries": ["blender", "blender.exe"],
        "version_flag": "--version",
        "default_port": 30111,
        "port_env": "AURORA_BLENDER_BRIDGE_PORT",
        "protocol": "cli+http_addon",
        "cli_template": ["{binary}", "--background", "--factory-startup", "--python", "{script}", "--"],
        "capabilities": [
            "modeling", "rigging", "animation", "cycles_render", "eevee_render",
            "export_glb", "export_fbx", "export_obj", "export_usd", "blend_scenes",
        ],
        "formats": [".blend", ".glb", ".gltf", ".fbx", ".obj", ".usd", ".usda", ".usdc", ".stl"],
        "search_globs": {
            "linux": [
                "~/.local/bin/blender",
                "~/.local/opt/blender-*/blender",
                "/opt/blender*/blender",
                "~/Applications/[Bb]lender*.AppImage",
                "~/Applications/blender*/blender",
                "/snap/bin/blender",
            ],
            "darwin": [
                "/Applications/Blender.app/Contents/MacOS/Blender",
                "~/Applications/Blender.app/Contents/MacOS/Blender",
            ],
            "win32": [
                "C:\\Program Files\\Blender Foundation\\Blender *\\blender.exe",
                "~\\scoop\\apps\\blender\\current\\blender.exe",
            ],
        },
        "install_spec": {
            "portable_supported": True,
            "connector_supported": True,
            "default_version": "5.1.1",
            "archive_urls": {
                "linux_x86_64": "https://download.blender.org/release/Blender5.1/blender-5.1.1-linux-x64.tar.xz",
            },
            "archive_type": "tar.xz",
            "symlink_name": "blender",
        },
        "description": "Modélisation 3D, rigging squelettique, animation, rendu Cycles/EEVEE, conversion .glb/.fbx/.obj/.usd/.blend et addon live HTTP :30111.",
    },
    "unity": {
        "app_id": "unity",
        "label": "Unity Engine & Hub",
        "category": "game_engine",
        "license_type": "proprietary_vendor_hub",
        "requires_vendor_hub": True,
        "binaries": ["Unity", "unityhub", "Unity.exe", "Unity Hub.exe"],
        # Unity Hub only installs and opens editors: it ignores -batchmode/-executeMethod and stays open
        # (a task run through it hangs until the timeout). It proves the vendor hub is there, not the engine.
        "launcher_binaries": ["unityhub", "Unity Hub.exe", "Unity Hub", "UnityHub*.AppImage"],
        "version_flag": "-version",
        "default_port": 30112,
        "port_env": "AURORA_UNITY_BRIDGE_PORT",
        "protocol": "batch_cli+http_editor_cs",
        "cli_template": [
            "{binary}", "-batchmode", "-nographics", "-quit",
            "-projectPath", "{project_path}", "-executeMethod", "AuroraUnityBridge.RunTask",
        ],
        "capabilities": [
            "import_glb", "import_fbx", "humanoid_avatar", "generic_avatar",
            "pbr_materials", "prefab_build", "editor_http_listener",
        ],
        "formats": [".glb", ".fbx", ".obj", ".prefab", ".unity"],
        "search_globs": {
            "linux": [
                "~/Unity/Hub/Editor/*/Editor/Unity",
                "/opt/unityhub/unityhub",
                "~/.local/bin/unityhub",
                "~/Applications/UnityHub*.AppImage",
            ],
            "darwin": [
                "/Applications/Unity/Hub/Editor/*/Unity.app/Contents/MacOS/Unity",
                "/Applications/Unity Hub.app/Contents/MacOS/Unity Hub",
            ],
            "win32": [
                "C:\\Program Files\\Unity\\Hub\\Editor\\*\\Editor\\Unity.exe",
                "C:\\Program Files\\Unity Hub\\Unity Hub.exe",
            ],
        },
        "install_spec": {
            "portable_supported": False,
            "connector_supported": True,
            "connector_rel_path": "Assets/Editor/AuroraUnityBridge.cs",
        },
        "description": "Moteur Unity & Unity Hub : exécution batch -executeMethod AuroraUnityBridge.RunTask + script C# Assets/Editor/AuroraUnityBridge.cs (Humanoid/Generic Avatar, PBR, HTTP :30112).",
    },
    "unreal": {
        "app_id": "unreal",
        "label": "Unreal Engine 5",
        "category": "game_engine",
        "license_type": "proprietary_vendor_hub",
        "requires_vendor_hub": True,
        "binaries": ["UnrealEditor-Cmd", "UnrealEditor", "UE5Editor", "UnrealEditor-Cmd.exe", "UnrealEditor.exe"],
        "version_flag": "-version",
        "default_port": 30010,
        "port_env": "AURORA_UNREAL_REMOTE_PORT",
        "protocol": "python_cli+remote_control_http",
        "cli_template": ["{binary}", "{project_path}", "-run=pythonscript", "-script={script}"],
        "capabilities": [
            "interchange_import", "skeletal_mesh_import", "asset_tools",
            "remote_control_http", "python_scripting",
        ],
        "formats": [".glb", ".gltf", ".fbx", ".obj", ".uasset", ".uproject"],
        "search_globs": {
            "linux": [
                "~/UnrealEngine/*/Engine/Binaries/Linux/UnrealEditor-Cmd",
                "~/UnrealEngine/*/Engine/Binaries/Linux/UnrealEditor",
                "/opt/UnrealEngine/*/Engine/Binaries/Linux/UnrealEditor-Cmd",
                "/opt/UnrealEngine/*/Engine/Binaries/Linux/UnrealEditor",
            ],
            "darwin": [
                "/Users/Shared/Epic Games/UE_*/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor",
            ],
            "win32": [
                "C:\\Program Files\\Epic Games\\UE_*\\Engine\\Binaries\\Win64\\UnrealEditor-Cmd.exe",
                "C:\\Program Files\\Epic Games\\UE_*\\Engine\\Binaries\\Win64\\UnrealEditor.exe",
            ],
        },
        "install_spec": {
            "portable_supported": False,
            "connector_supported": True,
            "connector_rel_path": "Content/Python/aurora_unreal_bridge.py",
        },
        "description": "Unreal Engine 5 : scripts Python -run=pythonscript, client Remote Control HTTP :30010 et déploiement de Content/Python/aurora_unreal_bridge.py (import_skeletal=True).",
    },
    "fusion360": {
        "app_id": "fusion360",
        "label": "Autodesk Fusion 360",
        "category": "cad_parametric",
        "license_type": "proprietary_vendor_hub",
        "requires_vendor_hub": True,
        "binaries": ["Fusion360", "FusionLauncher", "Fusion360.exe"],
        "version_flag": "--version",
        "default_port": 30114,
        "port_env": "AURORA_FUSION_BRIDGE_PORT",
        "protocol": "http_addin",
        "cli_template": ["{binary}"],
        "capabilities": [
            "parametric_sketch", "extrude_features", "export_step",
            "export_iges", "export_f3d", "export_stl", "export_obj",
        ],
        "formats": [".step", ".stp", ".iges", ".igs", ".f3d", ".stl", ".obj"],
        "search_globs": {
            "linux": [
                "~/.wine/drive_c/users/*/AppData/Local/Autodesk/webdeploy/production/*/Fusion360.exe",
                "~/.local/share/fusion360/**/Fusion360*",
            ],
            "darwin": [
                "~/Applications/Autodesk Fusion.app/Contents/MacOS/Autodesk Fusion",
                "/Applications/Autodesk Fusion 360.app/Contents/MacOS/Autodesk Fusion 360",
            ],
            "win32": [
                "~\\AppData\\Local\\Autodesk\\webdeploy\\production\\*\\Fusion360.exe",
            ],
        },
        "install_spec": {
            "portable_supported": False,
            "connector_supported": True,
            "connector_rel_path": "AuroraFusionBridge/AuroraFusionBridge.py",
        },
        "description": "Autodesk Fusion 360 : Add-In AuroraFusionBridge (.py + .manifest) exposant un serveur HTTP local :30114 pilotant adsk.core/adsk.fusion (STEP/IGES/F3D/STL/OBJ).",
    },
    "freecad": {
        "app_id": "freecad",
        "label": "FreeCAD (OpenCASCADE CAO)",
        "category": "cad_parametric",
        "license_type": "open_source",
        "requires_vendor_hub": False,
        "binaries": ["freecadcmd", "FreeCADCmd", "freecad", "FreeCAD", "FreeCADCmd.exe"],
        "version_flag": "--version",
        "default_port": 30116,
        "port_env": "AURORA_FREECAD_BRIDGE_PORT",
        "protocol": "cli+macro",
        "cli_template": ["{binary}", "{script}"],
        "capabilities": [
            "parametric_brep", "export_step", "export_brep", "export_iges",
            "export_fcstd", "export_stl", "export_glb",
        ],
        "formats": [".step", ".stp", ".brep", ".iges", ".igs", ".fcstd", ".stl", ".obj", ".glb"],
        "search_globs": {
            "linux": [
                "~/.local/bin/freecadcmd",
                "~/.local/bin/freecad",
                "~/Applications/FreeCAD*.AppImage",
                "/usr/bin/freecadcmd",
                "/usr/bin/freecad",
            ],
            "darwin": ["/Applications/FreeCAD.app/Contents/MacOS/FreeCADCmd"],
            "win32": ["C:\\Program Files\\FreeCAD *\\bin\\FreeCADCmd.exe"],
        },
        "install_spec": {
            "portable_supported": True,
            "connector_supported": True,
            "default_version": "1.0.0",
            "archive_urls": {
                "linux_x86_64": "https://github.com/FreeCAD/FreeCAD/releases/download/1.0.0/FreeCAD_1.0.0-conda-Linux-x86_64-py311.AppImage",
            },
            "archive_type": "appimage",
            "symlink_name": "freecadcmd",
        },
        "description": "FreeCAD CAO paramétrique OpenCASCADE : conversion et modélisation .step/.brep/.iges/.fcstd/.stl/.glb + macro AuroraFreeCADBridge.",
    },
    "openscad": {
        "app_id": "openscad",
        "label": "OpenSCAD CSG",
        "category": "cad_parametric",
        "license_type": "open_source",
        "requires_vendor_hub": False,
        "binaries": ["openscad", "openscad-nightly", "openscad.exe"],
        "version_flag": "--version",
        "default_port": None,
        "port_env": "",
        "protocol": "cli",
        "cli_template": ["{binary}", "-o", "{output_path}", "{input_path}"],
        "capabilities": ["csg_parametric", "scad_to_stl", "scad_to_3mf", "scad_to_off"],
        "formats": [".scad", ".stl", ".off", ".3mf", ".csg", ".dxf", ".svg"],
        "search_globs": {
            "linux": ["~/.local/bin/openscad", "~/Applications/OpenSCAD*.AppImage", "/usr/bin/openscad"],
            "darwin": ["/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD"],
            "win32": ["C:\\Program Files\\OpenSCAD\\openscad.exe"],
        },
        "install_spec": {
            "portable_supported": True,
            "connector_supported": False,
            "default_version": "2021.01",
            "archive_urls": {
                "linux_x86_64": "https://files.openscad.org/OpenSCAD-2021.01-x86_64.AppImage",
            },
            "archive_type": "appimage",
            "symlink_name": "openscad",
        },
        "description": "OpenSCAD CSG paramétrique : compilation directe .scad vers .stl, .off et .3mf.",
    },
    "godot": {
        "app_id": "godot",
        "label": "Godot Engine 4",
        "category": "game_engine",
        "license_type": "open_source",
        "requires_vendor_hub": False,
        "binaries": ["godot", "godot4", "Godot", "godot.exe"],
        "version_flag": "--version",
        "default_port": 30117,
        "port_env": "AURORA_GODOT_BRIDGE_PORT",
        "protocol": "headless_cli+plugin",
        "cli_template": ["{binary}", "--headless", "--path", "{project_path}", "--script", "{script}"],
        "capabilities": ["import_glb", "build_tscn", "skeleton3d", "animation_player", "editor_plugin"],
        "formats": [".glb", ".gltf", ".tscn", ".tres", ".res"],
        "search_globs": {
            "linux": ["~/.local/bin/godot", "~/.local/bin/godot4", "~/Applications/Godot_v4*"],
            "darwin": ["/Applications/Godot.app/Contents/MacOS/Godot"],
            "win32": ["C:\\Program Files\\Godot\\Godot*.exe"],
        },
        "install_spec": {
            "portable_supported": True,
            "connector_supported": True,
            "default_version": "4.3-stable",
            "archive_urls": {
                "linux_x86_64": "https://github.com/godotengine/godot/releases/download/4.3-stable/Godot_v4.3-stable_linux.x86_64.zip",
            },
            "archive_type": "zip",
            "symlink_name": "godot",
        },
        "description": "Godot Engine 4 : exécution --headless --script, génération .tscn (Skeleton3D / AnimationPlayer) depuis .glb et plugin addons/aurora_bridge/.",
    },
    "houdini": {
        "app_id": "houdini",
        "label": "SideFX Houdini",
        "category": "3d_dcc",
        "license_type": "proprietary_vendor_hub",
        "requires_vendor_hub": True,
        "binaries": ["hython", "houdini", "houdinifx", "hython.exe"],
        "version_flag": "--version",
        "default_port": 18811,
        "port_env": "AURORA_HOUDINI_RPC_PORT",
        "protocol": "hython+hrpyc",
        "cli_template": ["{binary}", "{script}"],
        "capabilities": ["procedural_hda", "vfx_sim", "usd_solaris", "hrpyc_rpc"],
        "formats": [".hip", ".hda", ".bgeo", ".usd", ".fbx", ".obj", ".glb"],
        "search_globs": {
            "linux": ["/opt/hfs*/bin/hython", "/opt/hfs*/bin/houdini"],
            "darwin": ["/Applications/Houdini/Houdini*/Frameworks/Houdini.framework/Versions/Current/Resources/bin/hython"],
            "win32": ["C:\\Program Files\\Side Effects Software\\Houdini *\\bin\\hython.exe"],
        },
        "install_spec": {"portable_supported": False, "connector_supported": False},
        "description": "SideFX Houdini : scripts hython et pont RPC hrpyc sur port :18811.",
    },
    "maya": {
        "app_id": "maya",
        "label": "Autodesk Maya",
        "category": "3d_dcc",
        "license_type": "proprietary_vendor_hub",
        "requires_vendor_hub": True,
        "binaries": ["mayapy", "maya", "mayapy.exe"],
        "version_flag": "-v",
        "default_port": 30115,
        "port_env": "AURORA_MAYA_BRIDGE_PORT",
        "protocol": "mayapy+commandPort",
        "cli_template": ["{binary}", "{script}"],
        "capabilities": ["rigging", "animation", "fbx_usd", "command_port"],
        "formats": [".ma", ".mb", ".fbx", ".obj", ".usd"],
        "search_globs": {
            "linux": ["/usr/autodesk/maya*/bin/mayapy"],
            "darwin": ["/Applications/Autodesk/maya*/Maya.app/Contents/bin/mayapy"],
            "win32": ["C:\\Program Files\\Autodesk\\Maya*\\bin\\mayapy.exe"],
        },
        "install_spec": {"portable_supported": False, "connector_supported": True, "connector_rel_path": "aurora_maya_bridge.py"},
        "description": "Autodesk Maya : interpréteur mayapy et pont commandPort :30115.",
    },
    "cinema4d": {
        "app_id": "cinema4d",
        "label": "Maxon Cinema 4D",
        "category": "3d_dcc",
        "license_type": "proprietary_vendor_hub",
        "requires_vendor_hub": True,
        "binaries": ["c4dpy", "Cinema 4D", "c4dpy.exe"],
        "version_flag": "--version",
        "default_port": 30118,
        "port_env": "AURORA_C4D_BRIDGE_PORT",
        "protocol": "c4dpy",
        "cli_template": ["{binary}", "{script}"],
        "capabilities": ["motion_graphics", "modeling", "c4d_python"],
        "formats": [".c4d", ".fbx", ".obj", ".glb", ".usd"],
        "search_globs": {
            "linux": ["/opt/maxon/cinema4d*/bin/c4dpy"],
            "darwin": ["/Applications/Maxon Cinema 4D */c4dpy.app/Contents/MacOS/c4dpy"],
            "win32": ["C:\\Program Files\\Maxon Cinema 4D *\\c4dpy.exe"],
        },
        "install_spec": {"portable_supported": False, "connector_supported": True, "connector_rel_path": "aurora_c4d_bridge.py"},
        "description": "Maxon Cinema 4D : automatisation c4dpy et échange FBX/glTF/USD.",
    },
    "krita": {
        "app_id": "krita",
        "label": "Krita",
        "category": "2d_textures",
        "license_type": "open_source",
        "requires_vendor_hub": False,
        "binaries": ["krita", "krita.exe"],
        "version_flag": "--version",
        "default_port": None,
        "port_env": "",
        "protocol": "cli+plugin",
        "cli_template": ["{binary}", "{input_path}", "--export", "--export-filename", "{output_path}"],
        "capabilities": ["textures_pbr", "sprites_2d", "export_png_psd"],
        "formats": [".kra", ".png", ".psd", ".tga", ".exr"],
        "search_globs": {
            "linux": ["~/.local/bin/krita", "~/Applications/krita*.appimage", "/usr/bin/krita"],
            "darwin": ["/Applications/krita.app/Contents/MacOS/krita"],
            "win32": ["C:\\Program Files\\Krita (x64)\\bin\\krita.exe"],
        },
        "install_spec": {"portable_supported": False, "connector_supported": True, "connector_rel_path": "aurora_krita_bridge.py"},
        "description": "Krita : peinture 2D, sprites, retouche de textures PBR et export automatisé.",
    },
    "blender_gltfpack_assimp": {
        "app_id": "blender_gltfpack_assimp",
        "label": "glTFpack / Assimp / Trimesh CLI",
        "category": "mesh_toolchain",
        "license_type": "open_source",
        "requires_vendor_hub": False,
        "binaries": ["gltfpack", "assimp", "trimesh"],
        "version_flag": "--version",
        "default_port": None,
        "port_env": "",
        "protocol": "cli",
        "cli_template": ["{binary}", "-i", "{input_path}", "-o", "{output_path}"],
        "capabilities": ["gltf_meshopt", "mesh_compression", "assimp_convert", "trimesh_inspect"],
        "formats": [".glb", ".gltf", ".fbx", ".obj", ".ply", ".stl", ".dae"],
        "search_globs": {
            "linux": ["~/.local/bin/gltfpack", "~/.local/bin/assimp", "~/.local/bin/trimesh", "/usr/bin/assimp"],
            "darwin": ["/opt/homebrew/bin/gltfpack", "/opt/homebrew/bin/assimp"],
            "win32": [],
        },
        "install_spec": {
            "portable_supported": True,
            "connector_supported": False,
            "default_version": "0.21",
            "archive_urls": {
                "linux_x86_64": "https://github.com/zeux/meshoptimizer/releases/download/v0.21/gltfpack-ubuntu.zip",
            },
            "archive_type": "zip",
            "symlink_name": "gltfpack",
        },
        "description": "Chaîne d'outillage maillage CLI (gltfpack meshopt, assimp, trimesh, pygltflib).",
    },
}


# =============================================================================
#  Validation & extraction sécurisée d'archives utilisateur
# =============================================================================

def _validate_archive_target(dest_dir: Path, member_name: str) -> Path:
    if not member_name or "\x00" in member_name:
        raise ValueError(f"Invalid archive entry name: {member_name!r}")
    norm = member_name.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        raise ValueError(f"Absolute path forbidden in archive: {member_name}")
    parts = [p for p in norm.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ValueError(f"Path traversal forbidden in archive: {member_name}")
    target = (dest_dir / Path(*parts)).resolve() if parts else dest_dir.resolve()
    root_res = dest_dir.resolve()
    if target != root_res and not target.is_relative_to(root_res):
        raise ValueError(f"Archive entry escapes target directory: {member_name}")
    return target


def _safe_extract_tar(archive_path: Path, dest_dir: Path) -> list[str]:
    extracted: list[str] = []
    dest_res = dest_dir.resolve()
    with tarfile.open(archive_path, "r:*") as tf:
        members = tf.getmembers()
        for member in members:
            if member.isdev() or member.ischr() or member.isblk() or member.isfifo():
                raise ValueError(f"Special device member forbidden in tar: {member.name}")
            target = _validate_archive_target(dest_res, member.name)
            if member.issym() or member.islnk():
                link_target = (target.parent / member.linkname).resolve()
                if not link_target.is_relative_to(dest_res):
                    raise ValueError(f"Symlink target escapes destination: {member.name} -> {member.linkname}")
        for member in members:
            target = _validate_archive_target(dest_res, member.name)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.issym():
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists() or target.is_symlink():
                    target.unlink()
                target.symlink_to(member.linkname)
                extracted.append(str(target))
            elif member.islnk():
                target.parent.mkdir(parents=True, exist_ok=True)
                src = _validate_archive_target(dest_res, member.linkname)
                if src.exists():
                    if target.exists():
                        target.unlink()
                    os.link(src, target)
                    extracted.append(str(target))
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                stream = tf.extractfile(member)
                if stream is None:
                    continue
                with stream, target.open("wb") as out:
                    shutil.copyfileobj(stream, out)
                if member.mode & 0o111:
                    target.chmod((target.stat().st_mode) | 0o755)
                extracted.append(str(target))
    return extracted


def _safe_extract_zip(archive_path: Path, dest_dir: Path) -> list[str]:
    extracted: list[str] = []
    dest_res = dest_dir.resolve()
    with zipfile.ZipFile(archive_path, "r") as zf:
        infos = zf.infolist()
        for info in infos:
            _validate_archive_target(dest_res, info.filename)
        for info in infos:
            target = _validate_archive_target(dest_res, info.filename)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)
            unix_mode = (info.external_attr >> 16) & 0o777
            if unix_mode & 0o111:
                target.chmod(target.stat().st_mode | 0o755)
            extracted.append(str(target))
    return extracted


# =============================================================================
#  Gestionnaire Principal DCCBridgeManager
# =============================================================================

class DCCBridgeManager:
    """Gestionnaire universel de ponts DCC/Moteurs 3D, cycle de vie & audit SHA-256."""

    def __init__(
        self,
        *,
        apps_root: Path | str | None = None,
        bin_dir: Path | str | None = None,
        workspace: Path | str | None = None,
        audit_log_path: Path | str | None = None,
        custom_adapters_path: Path | str | None = None,
        state_dir: Path | str | None = None,
    ) -> None:
        default_ws = Path(__file__).resolve().parents[2]
        self.workspace = Path(workspace or os.environ.get("AURORA_WORKSPACE") or default_ws).expanduser().resolve()
        self.apps_root = Path(
            apps_root
            or os.environ.get("AURORA_DCC_APPS_DIR")
            or (Path.home() / ".local" / "share" / "auroraia" / "dcc_apps")
        ).expanduser()
        self.bin_dir = Path(
            bin_dir
            or os.environ.get("AURORA_DCC_BIN_DIR")
            or (Path.home() / ".local" / "bin")
        ).expanduser()
        self.audit_log_path = Path(
            audit_log_path
            or os.environ.get("AURORA_DCC_AUDIT_LOG")
            or (self.workspace / ".aurora" / "dcc_audit.jsonl")
        ).expanduser()
        self.custom_adapters_path = Path(
            custom_adapters_path
            or (self.workspace / ".aurora" / "dcc_custom_adapters.json")
        ).expanduser()
        self.state_dir = Path(
            state_dir
            or (self.apps_root.parent / "dcc_state")
        ).expanduser()

    # ------------------------------------------------------------------
    #  Catalogue & Adaptateurs Custom
    # ------------------------------------------------------------------
    def _load_custom_adapters(self) -> dict[str, dict[str, Any]]:
        if not self.custom_adapters_path.is_file():
            return {}
        try:
            raw = json.loads(self.custom_adapters_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if isinstance(raw, dict) and isinstance(raw.get("apps"), dict):
            return {k: v for k, v in raw["apps"].items() if isinstance(v, dict)}
        if isinstance(raw, dict):
            return {k: v for k, v in raw.items() if isinstance(v, dict) and "label" in v}
        return {}

    def get_catalog(self) -> dict[str, dict[str, Any]]:
        catalog = deepcopy(DCC_CATALOG)
        for app_id, cfg in self._load_custom_adapters().items():
            entry = deepcopy(cfg)
            entry.setdefault("app_id", app_id)
            entry.setdefault("label", app_id)
            entry.setdefault("category", "custom_dcc")
            entry.setdefault("license_type", "custom")
            entry.setdefault("requires_vendor_hub", False)
            entry.setdefault("binaries", [app_id])
            entry.setdefault("version_flag", "--version")
            entry.setdefault("protocol", "cli")
            entry.setdefault("capabilities", ["execute"])
            entry.setdefault("formats", [])
            entry.setdefault("search_globs", {})
            entry.setdefault("install_spec", {"portable_supported": False, "connector_supported": bool(entry.get("connector_template"))})
            entry["is_custom"] = True
            catalog[app_id] = entry
        return catalog

    def register_custom_app(
        self,
        app_id: str,
        *,
        label: str,
        binaries: list[str] | tuple[str, ...] | None = None,
        category: str = "custom_dcc",
        cli_template: list[str] | None = None,
        default_port: int | None = None,
        protocol: str = "cli",
        capabilities: list[str] | None = None,
        formats: list[str] | None = None,
        search_globs: dict[str, list[str]] | None = None,
        install_spec: dict[str, Any] | None = None,
        connector_template: str | None = None,
        description: str = "",
        mission_id: str | None = None,
    ) -> dict[str, Any]:
        clean_id = (app_id or "").strip().lower()
        if not _APP_ID_RE.match(clean_id):
            raise ValueError(f"Invalid app_id: {app_id!r} (expected ^[a-z0-9][a-z0-9_-]{{0,63}}$)")
        if not label or not label.strip():
            raise ValueError("label is required")
        adapters = self._load_custom_adapters()
        entry: dict[str, Any] = {
            "app_id": clean_id,
            "label": label.strip(),
            "category": category,
            "license_type": "custom",
            "requires_vendor_hub": False,
            "binaries": list(binaries or [clean_id]),
            "version_flag": "--version",
            "default_port": default_port,
            "port_env": "",
            "protocol": protocol,
            "cli_template": list(cli_template or ["{binary}", "{input_path}"]),
            "capabilities": list(capabilities or ["execute"]),
            "formats": list(formats or []),
            "search_globs": dict(search_globs or {}),
            "install_spec": dict(install_spec or {"portable_supported": False, "connector_supported": bool(connector_template)}),
            "connector_template": connector_template or "",
            "description": description.strip() or f"Adaptateur DCC personnalisé pour {label.strip()}",
            "is_custom": True,
        }
        adapters[clean_id] = entry
        _atomic_write_json(self.custom_adapters_path, {"schema_version": "aurora.dcc_custom.v1", "apps": adapters})
        self.append_audit(
            event_type="register_custom",
            app_id=clean_id,
            action="register_custom_app",
            ok=True,
            mission_id=mission_id,
            details={"label": entry["label"], "protocol": protocol, "port": default_port},
        )
        return {"ok": True, "app": entry}

    # ------------------------------------------------------------------
    #  Manifests Aurora User-Space
    # ------------------------------------------------------------------
    def _manifest_path(self, app_id: str) -> Path:
        return self.apps_root / app_id / "install_manifest.json"

    def read_install_manifest(self, app_id: str) -> dict[str, Any] | None:
        manifest_path = self._manifest_path(app_id)
        if not manifest_path.is_file():
            return None
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    # ------------------------------------------------------------------
    #  Découverte & Inspection Réelles
    # ------------------------------------------------------------------
    @staticmethod
    def _os_key() -> str:
        if sys.platform.startswith("win"):
            return "win32"
        if sys.platform == "darwin":
            return "darwin"
        return "linux"

    def _find_binary_in_dir(self, folder: Path, candidate_names: list[str]) -> Path | None:
        if not folder.is_dir():
            return None
        names_lower = {n.lower(): n for n in candidate_names}
        # 1. Direct children
        for name in candidate_names:
            cand = folder / name
            if _is_exe(cand):
                return cand
        # 2. Shallow walk (depth <= 3) for extracted archives like blender-5.1.1-linux-x64/blender
        try:
            for root_str, dirs, files in os.walk(folder):
                rel_parts = Path(root_str).relative_to(folder).parts
                if len(rel_parts) > 3:
                    dirs[:] = []
                    continue
                dirs.sort()
                for fname in sorted(files):
                    f_low = fname.lower()
                    if f_low in names_lower or f_low.endswith(".appimage"):
                        cand = Path(root_str) / fname
                        if _is_exe(cand):
                            return cand
        except OSError:
            pass
        return None

    @staticmethod
    def _is_launcher_binary(path: str | Path, spec: dict[str, Any]) -> bool:
        """True when `path` is a vendor launcher (e.g. Unity Hub) listed in `launcher_binaries`: it is found
        like the engine but cannot run the engine's batch command line."""
        import fnmatch

        name = Path(path).name.lower()
        return any(fnmatch.fnmatch(name, str(p).lower()) for p in spec.get("launcher_binaries", []))

    def _locate_vendor_launcher(self, app_id: str, spec: dict[str, Any]) -> str | None:
        """Path of the vendor launcher (Unity Hub…) when one is installed, for reporting only."""
        if not spec.get("launcher_binaries"):
            return None
        only_launchers = {**spec, "launcher_binaries": []}
        only_launchers["binaries"] = [b for b in spec.get("binaries", []) if self._is_launcher_binary(b, spec)]
        only_launchers["search_globs"] = {
            k: [g for g in v if self._is_launcher_binary(g, spec)] for k, v in spec.get("search_globs", {}).items()
        }
        found, _ = self._locate_app_binary(app_id, only_launchers)
        return found

    def _locate_app_binary(self, app_id: str, spec: dict[str, Any]) -> tuple[str | None, str]:
        """Engine binary able to run the spec's command line. Vendor launchers (`launcher_binaries`) are
        never returned: with them excluded, an editor further down the search order is still found."""
        if spec.get("launcher_binaries"):
            engine_only = {**spec, "launcher_binaries": [],
                           "binaries": [b for b in spec.get("binaries", []) if not self._is_launcher_binary(b, spec)],
                           "search_globs": {k: [g for g in v if not self._is_launcher_binary(g, spec)]
                                            for k, v in spec.get("search_globs", {}).items()}}
            found, origin = self._locate_app_binary(app_id, engine_only)
            if found and self._is_launcher_binary(found, spec):  # e.g. a manifest pointing at the hub
                return None, "vendor_launcher_only"
            return found, origin
        binaries = [str(b) for b in spec.get("binaries", []) if str(b).strip()]
        manifest = self.read_install_manifest(app_id)

        # 1. Aurora user-space managed binary (prioritaire si explicitement géré par Aurora)
        if manifest and manifest.get("managed_by_aurora") and manifest.get("binary_path"):
            m_bin = Path(manifest["binary_path"])
            if _is_exe(m_bin):
                return str(m_bin), "aurora_managed"

        app_dir = self.apps_root / app_id
        found_managed = self._find_binary_in_dir(app_dir, binaries)
        if found_managed:
            return str(found_managed), "aurora_dcc_apps"

        # 2. Specific Blender locator when searching standard environment
        if app_id == "blender" and _locate_blender_tuple is not None and not os.environ.get("AURORA_DCC_SKIP_GLOBAL_BLENDER"):
            b_path, b_origin = _locate_blender_tuple()
            if b_path and Path(b_path).is_file():
                return b_path, f"blender_locator ({b_origin})"

        # 3. Aurora bin_dir symlinks / executables
        for name in binaries:
            cand = self.bin_dir / name
            if _is_exe(cand):
                return str(cand), "bin_dir"

        # 4. PATH
        for name in binaries:
            which = shutil.which(name)
            if which:
                return which, "PATH"

        # 5. Platform search globs
        os_key = self._os_key()
        for pattern in spec.get("search_globs", {}).get(os_key, []):
            expanded = os.path.expandvars(os.path.expanduser(pattern))
            p_exp = Path(expanded)
            if "*" in expanded or "?" in expanded:
                # Split at anchor
                anchor = Path(p_exp.anchor or "/")
                rel = expanded[len(p_exp.anchor):] if p_exp.anchor else expanded
                try:
                    matches = sorted(anchor.glob(rel), reverse=True)
                except OSError:
                    matches = []
                for m in matches:
                    if _is_exe(m):
                        return str(m), f"glob:{pattern}"
            elif _is_exe(p_exp):
                return str(p_exp), f"path:{pattern}"

        return None, "not_found"

    def _probe_version(self, binary_path: str, version_flag: str) -> str | None:
        if not binary_path or not version_flag:
            return None
        try:
            proc = subprocess.run(
                [binary_path, version_flag],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
            for line in combined.splitlines():
                m = _VERSION_RE.search(line)
                if m:
                    return m.group(1)
            first = combined.strip().splitlines()[0][:80] if combined.strip() else ""
            return first or None
        except Exception:
            return None

    def _effective_port(self, spec: dict[str, Any]) -> int | None:
        env_name = spec.get("port_env") or ""
        if env_name and os.environ.get(env_name):
            try:
                return int(os.environ[env_name])
            except ValueError:
                pass
        val = spec.get("default_port")
        return int(val) if isinstance(val, int) and val > 0 else None

    def inspect_app(self, app_id: str, *, fast: bool = False) -> dict[str, Any]:
        catalog = self.get_catalog()
        if app_id not in catalog:
            raise KeyError(f"Unknown DCC app: {app_id}")
        spec = catalog[app_id]
        binary_path, binary_origin = self._locate_app_binary(app_id, spec)
        manifest = self.read_install_manifest(app_id)
        managed = bool(manifest and manifest.get("managed_by_aurora"))
        port = self._effective_port(spec)
        health = None
        connected = False
        if port:
            if fast:
                connected = _probe_tcp("127.0.0.1", port, timeout=0.05)
            else:
                health = _probe_http_health("127.0.0.1", port, path="/remote/info" if app_id == "unreal" else "/health")
                connected = health is not None

        version = None
        if manifest and manifest.get("version"):
            version = str(manifest["version"])
        elif binary_path and not fast:
            version = self._probe_version(binary_path, str(spec.get("version_flag") or "--version"))

        connectors = list(manifest.get("connectors") or []) if manifest else []
        connector_ready = any(Path(c).exists() for c in connectors)

        if connected:
            status = "connected"
        elif binary_path:
            status = "installed"
        elif connector_ready:
            status = "connector_ready"
        elif spec.get("install_spec", {}).get("portable_supported"):
            status = "installable_portable"
        elif spec.get("install_spec", {}).get("connector_supported"):
            status = "connector_deployable"
        else:
            status = "not_installed"

        engine_binary_status = (
            "installed"
            if binary_path
            else ("not_installed_requires_vendor_hub" if spec.get("requires_vendor_hub") else "not_installed")
        )

        vendor_launcher = None if binary_path else self._locate_vendor_launcher(app_id, spec)

        return {
            "app_id": app_id,
            "label": spec["label"],
            "category": spec.get("category", "3d_dcc"),
            "vendor_launcher_path": vendor_launcher,
            "description": spec.get("description", ""),
            "protocol": spec.get("protocol", "cli"),
            "capabilities": list(spec.get("capabilities", [])),
            "formats": list(spec.get("formats", [])),
            "status": status,
            "installed": bool(binary_path),
            "connected": connected,
            "connector_ready": connector_ready,
            "connectors": connectors,
            "managed_by_aurora": managed,
            "install_mode": manifest.get("install_mode") if manifest else None,
            "engine_binary_status": engine_binary_status,
            "requires_vendor_hub": bool(spec.get("requires_vendor_hub")),
            "portable_install_supported": bool(spec.get("install_spec", {}).get("portable_supported")),
            "connector_supported": bool(spec.get("install_spec", {}).get("connector_supported")),
            "binary_path": binary_path,
            "binary_origin": binary_origin,
            "version": version,
            "port": port,
            "health": health,
            "is_custom": bool(spec.get("is_custom")),
        }

    def discover_all(
        self,
        app_ids: list[str] | None = None,
        *,
        fast: bool = False,
        record_audit: bool = False,
        mission_id: str | None = None,
    ) -> list[dict[str, Any]]:
        catalog = self.get_catalog()
        selected = app_ids if app_ids else list(catalog.keys())
        results: list[dict[str, Any]] = []
        for app_id in selected:
            if app_id not in catalog:
                continue
            results.append(self.inspect_app(app_id, fast=fast))
        if record_audit:
            self.append_audit(
                event_type="discover",
                app_id="all" if not app_ids else ",".join(selected[:4]),
                action="discover_all",
                ok=True,
                mission_id=mission_id,
                details={
                    "scanned": len(results),
                    "installed": [r["app_id"] for r in results if r["installed"]],
                    "connected": [r["app_id"] for r in results if r["connected"]],
                },
            )
        return results

    def runtime_summary(self, *, fast: bool = True) -> dict[str, Any]:
        apps = self.discover_all(fast=fast, record_audit=False)
        installed = [a for a in apps if a["installed"]]
        connected = [a for a in apps if a["connected"]]
        connectors = [a for a in apps if a["connector_ready"]]
        primary = next((a["binary_path"] for a in installed if a["app_id"] == "blender"), None) or (
            installed[0]["binary_path"] if installed else None
        )
        labels = ", ".join(a["label"] for a in installed[:4]) if installed else "aucune détectée"
        return {
            "total_catalog": len(apps),
            "available_count": len(installed),
            "connected_count": len(connected),
            "connector_ready_count": len(connectors),
            "installed_apps": [a["app_id"] for a in installed],
            "connected_apps": [a["app_id"] for a in connected],
            "primary_path": primary,
            "detail": f"{len(installed)}/{len(apps)} app(s) DCC installée(s) ({labels}), {len(connected)} connectée(s)",
        }

    # ------------------------------------------------------------------
    #  Déploiement de connecteurs / addons natifs
    # ------------------------------------------------------------------
    def deploy_connector(
        self,
        app_id: str,
        *,
        project_path: str | Path | None = None,
        port: int | None = None,
        mission_id: str | None = None,
    ) -> dict[str, Any]:
        catalog = self.get_catalog()
        if app_id not in catalog:
            raise KeyError(f"Unknown DCC app: {app_id}")
        spec = catalog[app_id]
        eff_port = port or self._effective_port(spec)
        deployed_files: list[str] = []

        if project_path:
            base_dir = Path(project_path).expanduser().resolve()
        else:
            base_dir = (self.apps_root / app_id / "connectors").resolve()

        if app_id == "blender":
            target = base_dir / "aurora_blender_live_addon.py"
            _atomic_write_text(target, render_blender_live_addon(port=eff_port or 30111))
            deployed_files.append(str(target))
        elif app_id == "unity":
            target = base_dir / "Assets" / "Editor" / "AuroraUnityBridge.cs"
            _atomic_write_text(target, render_unity_editor_bridge_cs(port=eff_port or 30112))
            deployed_files.append(str(target))
        elif app_id == "unreal":
            target = base_dir / "Content" / "Python" / "aurora_unreal_bridge.py"
            _atomic_write_text(target, render_unreal_python_bridge(remote_port=30010, bridge_port=eff_port or 30113))
            deployed_files.append(str(target))
        elif app_id == "fusion360":
            addin_dir = base_dir / "AuroraFusionBridge"
            py_src, manifest_src = render_fusion360_addin(port=eff_port or 30114)
            py_target = addin_dir / "AuroraFusionBridge.py"
            mf_target = addin_dir / "AuroraFusionBridge.manifest"
            _atomic_write_text(py_target, py_src)
            _atomic_write_text(mf_target, manifest_src)
            deployed_files.extend([str(py_target), str(mf_target)])
        elif app_id == "freecad":
            target = base_dir / "AuroraFreeCADBridge.py"
            _atomic_write_text(target, render_freecad_bridge(port=eff_port or 30116))
            deployed_files.append(str(target))
        elif app_id == "godot":
            cfg_src, gd_src = render_godot_plugin(port=eff_port or 30117)
            cfg_target = base_dir / "addons" / "aurora_bridge" / "plugin.cfg"
            gd_target = base_dir / "addons" / "aurora_bridge" / "aurora_bridge.gd"
            _atomic_write_text(cfg_target, cfg_src)
            _atomic_write_text(gd_target, gd_src)
            deployed_files.extend([str(cfg_target), str(gd_target)])
        elif app_id == "maya":
            target = base_dir / "aurora_maya_bridge.py"
            _atomic_write_text(target, render_maya_bridge(port=eff_port or 30115))
            deployed_files.append(str(target))
        elif app_id == "cinema4d":
            target = base_dir / "aurora_c4d_bridge.py"
            _atomic_write_text(target, render_c4d_bridge(port=eff_port or 30118))
            deployed_files.append(str(target))
        elif app_id == "krita":
            target = base_dir / "aurora_krita_bridge.py"
            _atomic_write_text(target, render_krita_bridge())
            deployed_files.append(str(target))
        elif spec.get("connector_template"):
            target = base_dir / f"aurora_{app_id}_bridge.py"
            _atomic_write_text(target, str(spec["connector_template"]))
            deployed_files.append(str(target))
        else:
            target = base_dir / f"aurora_{app_id}_connector.json"
            _atomic_write_json(target, {"app_id": app_id, "protocol": spec.get("protocol"), "cli_template": spec.get("cli_template")})
            deployed_files.append(str(target))

        self.append_audit(
            event_type="connector_deploy",
            app_id=app_id,
            action="deploy_connector",
            ok=True,
            mission_id=mission_id,
            details={"files": deployed_files, "project_path": str(project_path) if project_path else None},
        )
        return {"ok": True, "app_id": app_id, "deployed_files": deployed_files, "port": eff_port}

    # ------------------------------------------------------------------
    #  Installation & Désinstallation Autonomes (Espace Utilisateur)
    # ------------------------------------------------------------------
    @staticmethod
    def _download_to_file(url: str, dest: Path, timeout: float = 120.0) -> None:
        parsed = urlparse(url)
        if parsed.scheme == "file":
            src = Path(unquote(parsed.path))
            if not src.is_file():
                raise FileNotFoundError(f"Local archive URL does not exist: {src}")
            shutil.copy2(src, dest)
            return
        if parsed.scheme not in {"http", "https"}:
            raise ValueError(f"Unsupported archive URL scheme: {parsed.scheme}")
        req = Request(url, headers={"User-Agent": "AuroraIA-DCCBridge/1.0"})
        with urlopen(req, timeout=timeout) as resp, dest.open("wb") as out:
            shutil.copyfileobj(resp, out)

    def install_app(
        self,
        app_id: str,
        *,
        connector_only: bool = False,
        project_path: str | Path | None = None,
        archive_url: str | None = None,
        archive_path: str | Path | None = None,
        expected_sha256: str | None = None,
        version: str | None = None,
        force: bool = False,
        mission_id: str | None = None,
    ) -> dict[str, Any]:
        catalog = self.get_catalog()
        if app_id not in catalog:
            raise KeyError(f"Unknown DCC app: {app_id}")
        spec = catalog[app_id]
        app_dir = (self.apps_root / app_id).resolve()
        app_dir.mkdir(parents=True, exist_ok=True)
        existing_manifest = self.read_install_manifest(app_id)
        if existing_manifest and existing_manifest.get("managed_by_aurora") and not force and not connector_only:
            bin_p = existing_manifest.get("binary_path")
            if bin_p and _is_exe(Path(bin_p)):
                return {
                    "ok": True,
                    "app_id": app_id,
                    "already_installed": True,
                    "managed_by_aurora": True,
                    "binary_path": bin_p,
                    "version": existing_manifest.get("version"),
                    "manifest": existing_manifest,
                }

        install_spec = spec.get("install_spec") or {}
        has_local_source = bool(archive_path or archive_url)
        os_arch_key = f"{self._os_key()}_{platform.machine().lower()}"
        default_url = (install_spec.get("archive_urls") or {}).get(os_arch_key)
        effective_connector_only = bool(connector_only) or (not has_local_source and not install_spec.get("portable_supported"))

        connectors: list[str] = []
        if install_spec.get("connector_supported") or effective_connector_only or project_path:
            dep = self.deploy_connector(app_id, project_path=project_path, mission_id=mission_id)
            connectors = dep["deployed_files"]

        if effective_connector_only:
            current_bin, _ = self._locate_app_binary(app_id, spec)
            engine_status = (
                "installed"
                if current_bin
                else ("not_installed_requires_vendor_hub" if spec.get("requires_vendor_hub") else "not_installed")
            )
            manifest = {
                "schema_version": "aurora.dcc_manifest.v1",
                "app_id": app_id,
                "managed_by_aurora": True,
                "install_mode": "connector_only",
                "version": version or "connector-1.0.0",
                "binary_path": current_bin,
                "engine_binary_status": engine_status,
                "install_dir": str(app_dir),
                "installed_files": list(connectors),
                "symlinks": [],
                "connectors": connectors,
                "sha256": None,
                "installed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            _atomic_write_json(self._manifest_path(app_id), manifest)
            self.append_audit(
                event_type="install",
                app_id=app_id,
                action="install_connector_only",
                ok=True,
                version=manifest["version"],
                binary_path=current_bin,
                mission_id=mission_id,
                details={"engine_binary_status": engine_status, "connectors": connectors},
            )
            return {
                "ok": True,
                "app_id": app_id,
                "install_mode": "connector_only",
                "managed_by_aurora": True,
                "engine_binary_status": engine_status,
                "connectors": connectors,
                "manifest": manifest,
            }

        source_url = archive_url or default_url
        if not archive_path and not source_url:
            raise RuntimeError(f"No portable archive source available for {app_id} on {os_arch_key}")

        with tempfile.TemporaryDirectory(prefix=f"aurora-dcc-{app_id}-") as tmp_dir:
            tmp_path = Path(tmp_dir)
            if archive_path:
                src_file = Path(archive_path).expanduser().resolve()
                if not src_file.is_file():
                    raise FileNotFoundError(f"Archive path not found: {src_file}")
                staged = tmp_path / src_file.name
                shutil.copy2(src_file, staged)
            else:
                url_name = Path(urlparse(str(source_url)).path).name or f"{app_id}.pkg"
                staged = tmp_path / url_name
                self._download_to_file(str(source_url), staged)

            actual_sha = _sha256_file(staged)
            if expected_sha256 and actual_sha.lower() != expected_sha256.strip().lower():
                raise ValueError(f"SHA-256 mismatch for {app_id}: expected {expected_sha256}, got {actual_sha}")

            payload_dir = app_dir / "payload"
            if payload_dir.exists() and force:
                shutil.rmtree(payload_dir)
            payload_dir.mkdir(parents=True, exist_ok=True)

            lower_name = staged.name.lower()
            archive_type = str(install_spec.get("archive_type") or "").lower()
            if lower_name.endswith(".zip"):
                installed_files = _safe_extract_zip(staged, payload_dir)
            elif lower_name.endswith((".tar.xz", ".tar.gz", ".tgz", ".tar.bz2", ".tar")):
                installed_files = _safe_extract_tar(staged, payload_dir)
            elif lower_name.endswith((".appimage", ".exe")):
                dest_bin = payload_dir / staged.name
                shutil.copy2(staged, dest_bin)
                dest_bin.chmod(dest_bin.stat().st_mode | 0o755)
                installed_files = [str(dest_bin)]
            elif archive_type == "zip":
                installed_files = _safe_extract_zip(staged, payload_dir)
            elif archive_type.startswith("tar"):
                installed_files = _safe_extract_tar(staged, payload_dir)
            else:
                dest_bin = payload_dir / staged.name
                shutil.copy2(staged, dest_bin)
                dest_bin.chmod(dest_bin.stat().st_mode | 0o755)
                installed_files = [str(dest_bin)]

        binaries = [str(b) for b in spec.get("binaries", []) if str(b).strip()]
        if lower_name.endswith(".appimage"):
            binaries.append(staged.name)
        exe_path = self._find_binary_in_dir(payload_dir, binaries)
        if exe_path is None:
            # Check any executable file in payload_dir
            for cand in sorted(payload_dir.rglob("*")):
                if cand.is_file() and (os.access(cand, os.X_OK) or cand.suffix.lower() in {".appimage", ".exe"}):
                    exe_path = cand
                    break
        if exe_path is None:
            raise RuntimeError(f"No executable binary found inside extracted archive for {app_id}")

        exe_path.chmod(exe_path.stat().st_mode | 0o755)
        detected_version = version or self._probe_version(str(exe_path), str(spec.get("version_flag") or "--version")) or str(install_spec.get("default_version") or "unknown")

        self.bin_dir.mkdir(parents=True, exist_ok=True)
        symlink_name = str(install_spec.get("symlink_name") or (binaries[0] if binaries else app_id))
        symlink_path = self.bin_dir / symlink_name
        created_symlinks: list[str] = []
        symlink_skipped_reason = None

        if symlink_path.exists() or symlink_path.is_symlink():
            # Protect pre-existing user/system binaries outside apps_root!
            try:
                resolved_existing = symlink_path.resolve()
                inside_aurora = resolved_existing.is_relative_to(self.apps_root.resolve())
            except OSError:
                inside_aurora = False
            if inside_aurora:
                symlink_path.unlink(missing_ok=True)
                symlink_path.symlink_to(exe_path)
                created_symlinks.append(str(symlink_path))
            else:
                symlink_skipped_reason = f"Preserved existing external binary at {symlink_path}"
        else:
            symlink_path.symlink_to(exe_path)
            created_symlinks.append(str(symlink_path))

        manifest = {
            "schema_version": "aurora.dcc_manifest.v1",
            "app_id": app_id,
            "managed_by_aurora": True,
            "install_mode": "binary_and_connector" if connectors else "binary_portable",
            "version": detected_version,
            "binary_path": str(exe_path),
            "engine_binary_status": "installed",
            "install_dir": str(app_dir),
            "installed_files": installed_files,
            "symlinks": created_symlinks,
            "connectors": connectors,
            "sha256": actual_sha,
            "symlink_skipped_reason": symlink_skipped_reason,
            "installed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        _atomic_write_json(self._manifest_path(app_id), manifest)
        self.append_audit(
            event_type="install",
            app_id=app_id,
            action="install_app",
            ok=True,
            version=detected_version,
            binary_path=str(exe_path),
            mission_id=mission_id,
            details={"sha256": actual_sha, "symlinks": created_symlinks, "connectors": connectors},
        )
        return {
            "ok": True,
            "app_id": app_id,
            "managed_by_aurora": True,
            "binary_path": str(exe_path),
            "version": detected_version,
            "symlinks": created_symlinks,
            "connectors": connectors,
            "symlink_skipped_reason": symlink_skipped_reason,
            "manifest": manifest,
        }

    def uninstall_app(
        self,
        app_id: str,
        *,
        purge_connector: bool = True,
        mission_id: str | None = None,
    ) -> dict[str, Any]:
        catalog = self.get_catalog()
        spec = catalog.get(app_id, {})
        manifest = self.read_install_manifest(app_id)
        if not manifest or manifest.get("managed_by_aurora") is not True:
            existing_bin = None
            if spec:
                existing_bin, _ = self._locate_app_binary(app_id, spec)
            msg = (
                f"Refused to uninstall {app_id}: not installed/managed by Aurora (install_manifest.json missing or managed_by_aurora!=true)"
                + (f"; existing unmanaged binary at {existing_bin} preserved" if existing_bin else "")
            )
            self.append_audit(
                event_type="uninstall",
                app_id=app_id,
                action="uninstall_refused",
                ok=False,
                binary_path=existing_bin,
                mission_id=mission_id,
                details={"refused": True, "reason": msg},
            )
            return {"ok": False, "app_id": app_id, "refused": True, "error": msg}

        apps_root_res = self.apps_root.resolve()
        expected_dir = (apps_root_res / app_id).resolve()
        removed_symlinks: list[str] = []
        removed_connectors: list[str] = []

        for sym_str in manifest.get("symlinks") or []:
            sym = Path(sym_str)
            if sym.is_symlink():
                try:
                    target_res = sym.resolve()
                    if target_res.is_relative_to(expected_dir):
                        sym.unlink()
                        removed_symlinks.append(str(sym))
                except OSError:
                    pass

        if purge_connector:
            for conn_str in manifest.get("connectors") or []:
                conn = Path(conn_str)
                try:
                    if conn.is_file():
                        conn.unlink()
                        removed_connectors.append(str(conn))
                except OSError:
                    pass

        if expected_dir.is_dir() and expected_dir.is_relative_to(apps_root_res):
            shutil.rmtree(expected_dir)

        verified_removed = not expected_dir.exists() and not any(Path(s).exists() or Path(s).is_symlink() for s in removed_symlinks)
        self.append_audit(
            event_type="uninstall",
            app_id=app_id,
            action="uninstall_app",
            ok=verified_removed,
            version=manifest.get("version"),
            binary_path=manifest.get("binary_path"),
            mission_id=mission_id,
            details={
                "removed_symlinks": removed_symlinks,
                "removed_connectors": removed_connectors,
                "purge_connector": bool(purge_connector),
                "verified_removed": verified_removed,
            },
        )
        return {
            "ok": verified_removed,
            "app_id": app_id,
            "removed_symlinks": removed_symlinks,
            "removed_connectors": removed_connectors,
            "verified_removed": verified_removed,
        }

    # ------------------------------------------------------------------
    #  Connexion & Exécution Unifiées (CLI / HTTP / Éphémère)
    # ------------------------------------------------------------------
    def connect_app(
        self,
        app_id: str,
        *,
        project_path: str | Path | None = None,
        port: int | None = None,
        launch_live: bool = False,
        mission_id: str | None = None,
    ) -> dict[str, Any]:
        info = self.inspect_app(app_id, fast=False)
        eff_port = port or info.get("port")
        deployed = None
        if project_path or info.get("connector_supported"):
            deployed = self.deploy_connector(app_id, project_path=project_path, port=eff_port, mission_id=mission_id)

        live_health = _probe_http_health("127.0.0.1", eff_port, path="/remote/info" if app_id == "unreal" else "/health") if eff_port else None
        launched_pid = None

        if launch_live and live_health is None and app_id == "blender" and info.get("binary_path"):
            addon_path = (deployed or {}).get("deployed_files", [None])[0]
            if addon_path and Path(addon_path).is_file():
                bootstrap = self.state_dir / f"blender_live_{eff_port or 30111}.py"
                bootstrap.parent.mkdir(parents=True, exist_ok=True)
                _atomic_write_text(
                    bootstrap,
                    f"import sys, time\nsys.path.insert(0, {json.dumps(str(Path(addon_path).parent))})\n"
                    f"import aurora_blender_live_addon as ab\nab.start_bridge_server({int(eff_port or 30111)})\n",
                )
                proc = subprocess.Popen(
                    [info["binary_path"], "--background", "--factory-startup", "--python-exit-code", "0", "--python", str(bootstrap)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=(os.name == "posix"),
                )
                launched_pid = proc.pid

        connected = live_health is not None or bool(info.get("installed")) or bool(deployed)
        self.append_audit(
            event_type="connect",
            app_id=app_id,
            action="connect_app",
            ok=connected,
            version=info.get("version"),
            binary_path=info.get("binary_path"),
            mission_id=mission_id,
            details={
                "port": eff_port,
                "live_connected": live_health is not None,
                "connector_deployed": bool(deployed),
                "launched_pid": launched_pid,
            },
        )
        return {
            "ok": connected,
            "app_id": app_id,
            "label": info["label"],
            "installed": info["installed"],
            "binary_path": info["binary_path"],
            "version": info["version"],
            "engine_binary_status": info["engine_binary_status"],
            "port": eff_port,
            "live_health": live_health,
            "connector": deployed,
            "launched_pid": launched_pid,
        }

    def execute_task(
        self,
        app_id: str,
        task: str,
        *,
        payload: dict[str, Any] | None = None,
        project_path: str | Path | None = None,
        input_path: str | Path | None = None,
        output_path: str | Path | None = None,
        ephemeral: bool = False,
        keep_installed: bool = False,
        install_kwargs: dict[str, Any] | None = None,
        timeout_seconds: float = 300.0,
        mission_id: str | None = None,
    ) -> dict[str, Any]:
        catalog = self.get_catalog()
        if app_id not in catalog:
            raise KeyError(f"Unknown DCC app: {app_id}")
        spec = catalog[app_id]
        data = dict(payload or {})
        if input_path and "input_path" not in data:
            data["input_path"] = str(input_path)
        if output_path and "output_path" not in data:
            data["output_path"] = str(output_path)
        if project_path and "project_path" not in data:
            data["project_path"] = str(project_path)
        data.setdefault("action", task)

        installed_during_task = False
        uninstalled_after = False
        info = self.inspect_app(app_id, fast=True)

        if not info["installed"] and ephemeral:
            install_res = self.install_app(
                app_id,
                project_path=project_path,
                mission_id=mission_id,
                **(install_kwargs or {}),
            )
            installed_during_task = bool(install_res.get("ok"))
            info = self.inspect_app(app_id, fast=False)

        result: dict[str, Any]
        try:
            eff_port = self._effective_port(spec)
            # 1. Live HTTP bridge if listening
            if eff_port and _probe_tcp("127.0.0.1", eff_port):
                url = f"http://127.0.0.1:{eff_port}/execute"
                req = Request(
                    url,
                    data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req, timeout=min(timeout_seconds, 120.0)) as resp:
                    raw = resp.read(1024 * 1024).decode("utf-8", errors="replace")
                    parsed = json.loads(raw) if raw.strip() else {"ok": True}
                    result = {"ok": bool(parsed.get("ok", True)), "mode": "live_http", "port": eff_port, "response": parsed}
            # 2. Local CLI execution
            elif info["installed"] and info.get("binary_path"):
                result = self._execute_cli(app_id, spec, info["binary_path"], task, data, timeout_seconds=timeout_seconds)
            # 3. Proprietary engine missing locally: deploy connector & write task envelope
            else:
                conn = self.deploy_connector(app_id, project_path=project_path, mission_id=mission_id)
                result = {
                    "ok": False,
                    "mode": "connector_staged",
                    "engine_binary_status": info["engine_binary_status"],
                    "deployed_files": conn["deployed_files"],
                    "error": f"{spec['label']} binary not available locally ({info['engine_binary_status']}); connector deployed cleanly.",
                }
        finally:
            if ephemeral and installed_during_task and not keep_installed:
                un_res = self.uninstall_app(app_id, purge_connector=True, mission_id=mission_id)
                uninstalled_after = bool(un_res.get("ok"))

        self.append_audit(
            event_type="execute",
            app_id=app_id,
            action=task,
            ok=bool(result.get("ok")),
            version=info.get("version"),
            binary_path=info.get("binary_path"),
            mission_id=mission_id,
            details={
                "mode": result.get("mode"),
                "ephemeral": bool(ephemeral),
                "installed_during_task": installed_during_task,
                "uninstalled_after": uninstalled_after,
                "input_path": data.get("input_path"),
                "output_path": data.get("output_path"),
            },
        )
        return {
            **result,
            "app_id": app_id,
            "task": task,
            "version": info.get("version"),
            "binary_path": info.get("binary_path"),
            "ephemeral_lifecycle": {
                "ephemeral": bool(ephemeral),
                "installed_during_task": installed_during_task,
                "uninstalled_after": uninstalled_after,
            },
        }

    def _execute_cli(
        self,
        app_id: str,
        spec: dict[str, Any],
        binary_path: str,
        task: str,
        data: dict[str, Any],
        *,
        timeout_seconds: float,
    ) -> dict[str, Any]:
        argv: list[str]
        script_path = data.get("script_path")
        script_code = data.get("script_code")
        tmp_dir: tempfile.TemporaryDirectory[str] | None = None
        try:
            if (
                app_id == "blender"
                and not script_path
                and not data.get("argv")
                and data.get("input_path")
                and task not in {"version", "health", "probe"}
            ):
                in_p = str(data["input_path"])
                out_p = str(data.get("output_path") or "")
                script_code = (
                    "import bpy, json\n"
                    "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
                    f"in_p = {in_p!r}\n"
                    f"out_p = {out_p!r}\n"
                    "low = in_p.lower()\n"
                    "if low.endswith(('.glb', '.gltf')):\n"
                    "    bpy.ops.import_scene.gltf(filepath=in_p)\n"
                    "elif low.endswith('.fbx'):\n"
                    "    bpy.ops.import_scene.fbx(filepath=in_p)\n"
                    "elif low.endswith('.obj'):\n"
                    "    bpy.ops.wm.obj_import(filepath=in_p)\n"
                    "elif low.endswith('.stl'):\n"
                    "    bpy.ops.wm.stl_import(filepath=in_p)\n"
                    "if out_p:\n"
                    "    bpy.ops.export_scene.gltf(filepath=out_p, export_format='GLB')\n"
                    "arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']\n"
                    "meshes = [o for o in bpy.data.objects if o.type == 'MESH']\n"
                    "print('AURORA_BLENDER_CLI_OK', json.dumps({'armatures': len(arms), 'meshes': len(meshes), 'output': out_p or in_p}))\n"
                )

            if script_code and not script_path:
                tmp_dir = tempfile.TemporaryDirectory(prefix=f"aurora-{app_id}-")
                ext = ".gd" if app_id == "godot" else ".scad" if app_id == "openscad" else ".py"
                sfile = Path(tmp_dir.name) / f"task{ext}"
                sfile.write_text(str(script_code), encoding="utf-8")
                script_path = str(sfile)

            template_list = list(spec.get("cli_template") or [])
            template_joined = " ".join(template_list)
            needs_script = "{script}" in template_joined
            needs_input = "{input_path}" in template_joined
            needs_output = "{output_path}" in template_joined

            if isinstance(data.get("argv"), list) and data["argv"]:
                argv = [binary_path, *[str(a) for a in data["argv"]]]
            elif script_path:
                template = template_list or ["{binary}", "{script}"]
                mapping = {
                    "binary": binary_path,
                    "script": str(script_path),
                    "project_path": str(data.get("project_path") or self.workspace),
                    "input_path": str(data.get("input_path") or ""),
                    "output_path": str(data.get("output_path") or ""),
                }
                argv = [arg.format(**mapping) for arg in template if arg.format(**mapping)]
            elif (
                template_list
                and not needs_script
                and (not needs_input or bool(data.get("input_path")))
                and (not needs_output or bool(data.get("output_path")))
                and (needs_input or needs_output or data.get("project_path"))
                and task not in {"version", "health", "probe"}
            ):
                mapping = {
                    "binary": binary_path,
                    "script": "",
                    "project_path": str(data.get("project_path") or self.workspace),
                    "input_path": str(data.get("input_path") or ""),
                    "output_path": str(data.get("output_path") or ""),
                }
                argv = [arg.format(**mapping) for arg in template_list if arg.format(**mapping)]
            else:
                # Safe inspection/version invocation when only task is requested without script
                flag = str(spec.get("version_flag") or "--version")
                argv = [binary_path, flag] if task in {"version", "health", "probe"} else [binary_path, *(shlex.split(str(data.get("args_str") or "")) or [flag])]

            proc = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
                cwd=str(data.get("cwd") or self.workspace),
            )
            return {
                "ok": proc.returncode == 0,
                "mode": "cli",
                "exit_code": proc.returncode,
                "argv": argv,
                "stdout": (proc.stdout or "")[-4000:],
                "stderr": (proc.stderr or "")[-2000:],
            }
        finally:
            if tmp_dir is not None:
                tmp_dir.cleanup()

    # ------------------------------------------------------------------
    #  Journal d'Audit Chaîné SHA-256 & Résumé Utilisateur
    # ------------------------------------------------------------------
    def append_audit(
        self,
        *,
        event_type: str,
        app_id: str,
        action: str,
        ok: bool = True,
        version: str | None = None,
        binary_path: str | None = None,
        mission_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        catalog = self.get_catalog()
        label = (catalog.get(app_id) or {}).get("label", app_id)
        lock_file = self.audit_log_path.with_suffix(".lock")
        with _file_lock(lock_file):
            self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
            prev_sha = _GENESIS_SHA256
            seq = 1
            if self.audit_log_path.is_file():
                lines = [ln for ln in self.audit_log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
                if lines:
                    last = json.loads(lines[-1])
                    prev_sha = str(last.get("entry_sha256") or _GENESIS_SHA256)
                    seq = int(last.get("seq") or len(lines)) + 1
            ts = time.time()
            entry_core: dict[str, Any] = {
                "seq": seq,
                "ts": ts,
                "iso_ts": datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "event_type": event_type,
                "app_id": app_id,
                "label": label,
                "action": action,
                "version": version,
                "binary_path": binary_path,
                "mission_id": mission_id,
                "ok": bool(ok),
                "details": details or {},
                "prev_sha256": prev_sha,
            }
            entry_sha = hashlib.sha256(_canonical_json(entry_core).encode("utf-8")).hexdigest()
            entry = {**entry_core, "entry_sha256": entry_sha}
            with self.audit_log_path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            return entry

    def read_audit_entries(
        self,
        *,
        mission_id: str | None = None,
        since_ts: float | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        if not self.audit_log_path.is_file():
            return []
        entries: list[dict[str, Any]] = []
        for raw_line in self.audit_log_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if mission_id and item.get("mission_id") != mission_id:
                continue
            if since_ts is not None and float(item.get("ts") or 0.0) < float(since_ts):
                continue
            entries.append(item)
        if limit is not None and limit > 0:
            return entries[-int(limit):]
        return entries

    def verify_audit_chain(self) -> dict[str, Any]:
        if not self.audit_log_path.is_file():
            return {"valid": True, "count": 0, "errors": []}
        expected_prev = _GENESIS_SHA256
        errors: list[str] = []
        count = 0
        for idx, raw_line in enumerate(self.audit_log_path.read_text(encoding="utf-8").splitlines(), 1):
            line = raw_line.strip()
            if not line:
                continue
            count += 1
            try:
                entry = json.loads(line)
            except ValueError as exc:
                errors.append(f"line {idx}: invalid JSON ({exc})")
                continue
            if entry.get("prev_sha256") != expected_prev:
                errors.append(f"line {idx}: prev_sha256 mismatch")
            recorded_sha = entry.get("entry_sha256")
            core = {k: v for k, v in entry.items() if k != "entry_sha256"}
            recomputed = hashlib.sha256(_canonical_json(core).encode("utf-8")).hexdigest()
            if recorded_sha != recomputed:
                errors.append(f"line {idx}: entry_sha256 tamper detected")
            expected_prev = str(recorded_sha or "")
        return {"valid": len(errors) == 0, "count": count, "errors": errors, "head_sha256": expected_prev}

    def format_user_traceability_summary(
        self,
        *,
        mission_id: str | None = None,
        since_ts: float | None = None,
    ) -> dict[str, Any]:
        entries = self.read_audit_entries(mission_id=mission_id, since_ts=since_ts)
        usage_types = {"execute", "connect", "usage", "connector_deploy"}
        lifecycle_types = {"install", "uninstall", "connector_deploy"}

        apps_map: dict[str, dict[str, Any]] = {}
        lifecycle_actions: list[dict[str, Any]] = []

        for entry in entries:
            etype = str(entry.get("event_type") or "")
            app_id = str(entry.get("app_id") or "")
            if not app_id or app_id == "all":
                continue

            if etype in lifecycle_types:
                lifecycle_actions.append({
                    "event_type": etype,
                    "app_id": app_id,
                    "label": entry.get("label", app_id),
                    "version": entry.get("version"),
                    "ok": bool(entry.get("ok")),
                    "ts": entry.get("ts"),
                    "details": entry.get("details") or {},
                })

            if etype in usage_types or etype in {"install", "uninstall"}:
                rec = apps_map.setdefault(
                    app_id,
                    {
                        "app_id": app_id,
                        "label": entry.get("label", app_id),
                        "version": entry.get("version"),
                        "binary_path": entry.get("binary_path"),
                        "actions": [],
                        "installed_by_aurora": False,
                        "uninstalled_after": False,
                        "connector_deployed": False,
                        "used_in_execution": False,
                    },
                )
                if entry.get("version"):
                    rec["version"] = entry["version"]
                if entry.get("binary_path"):
                    rec["binary_path"] = entry["binary_path"]
                act = str(entry.get("action") or etype)
                if etype in usage_types and act not in rec["actions"]:
                    rec["actions"].append(act)
                if etype in usage_types:
                    rec["used_in_execution"] = True
                details = entry.get("details") or {}
                if etype == "install" and entry.get("ok"):
                    rec["installed_by_aurora"] = True
                if details.get("installed_during_task"):
                    rec["installed_by_aurora"] = True
                if (etype == "uninstall" and entry.get("ok")) or details.get("uninstalled_after"):
                    rec["uninstalled_after"] = True
                if etype == "connector_deploy" or details.get("connector_deployed"):
                    rec["connector_deployed"] = True

        used_apps = [
            rec for rec in apps_map.values()
            if rec["used_in_execution"] or rec["installed_by_aurora"] or rec["uninstalled_after"]
        ]
        used_any = bool(used_apps or lifecycle_actions)
        if not used_any:
            message_fr = "Aucune application externe tierce mobilisée (pipeline natif Aurora autonome)."
        else:
            segments: list[str] = []
            for app in used_apps:
                ver = f" {app['version']}" if app.get("version") else ""
                acts = ", ".join(app["actions"]) if app["actions"] else "cycle de vie"
                notes: list[str] = []
                if app["installed_by_aurora"] and app["uninstalled_after"]:
                    notes.append("installé puis désinstallé à la volée")
                elif app["installed_by_aurora"]:
                    notes.append("installé par Aurora")
                elif app["uninstalled_after"]:
                    notes.append("désinstallé ensuite")
                if app["connector_deployed"] and "deploy_connector" not in app["actions"]:
                    notes.append("pont déployé")
                suffix = f" [{'; '.join(notes)}]" if notes else ""
                segments.append(f"{app['label']}{ver} ({acts}){suffix}")
            message_fr = "Applications externes mobilisées : " + " ; ".join(segments) + "."

        return {
            "used_any": used_any,
            "used_apps": used_apps,
            "lifecycle_actions": lifecycle_actions,
            "message_fr": message_fr,
            "mission_id": mission_id,
        }


# =============================================================================
#  Helper universel 1-ligne pour tous les modules d'AuroraIA
# =============================================================================

def record_dcc_usage(
    app_id: str,
    action: str,
    *,
    details: dict[str, Any] | None = None,
    mission_id: str | None = None,
    binary_path: str | None = None,
    version: str | None = None,
    audit_log_path: Path | str | None = None,
    workspace: Path | str | None = None,
) -> dict[str, Any]:
    """Enregistre en 1 ligne l'utilisation d'une application externe depuis tout module AuroraIA."""
    mgr = DCCBridgeManager(workspace=workspace, audit_log_path=audit_log_path)
    return mgr.append_audit(
        event_type="usage",
        app_id=app_id,
        action=action,
        ok=True,
        version=version,
        binary_path=binary_path,
        mission_id=mission_id,
        details=details,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AuroraIA Universal DCC & 3D Engine Bridge Manager")
    parser.add_argument("--workspace", default=None, help="Workspace AuroraIA")
    parser.add_argument("--discover", action="store_true", help="Découvrir toutes les apps DCC")
    parser.add_argument("--inspect", metavar="APP_ID", help="Inspecter une app DCC")
    parser.add_argument("--connect", metavar="APP_ID", help="Connecter / déployer le pont d'une app DCC")
    parser.add_argument("--execute", metavar="APP_ID", help="Exécuter une tâche sur une app DCC")
    parser.add_argument("--install", metavar="APP_ID", help="Installer une app ou son connecteur en espace utilisateur")
    parser.add_argument("--uninstall", metavar="APP_ID", help="Désinstaller une app gérée par Aurora")
    parser.add_argument("--audit", action="store_true", help="Lire le journal d'audit chaîné SHA-256")
    parser.add_argument("--task", default="health", help="Nom de la tâche pour --execute")
    parser.add_argument("--payload-json", default="{}", help="Payload JSON pour --execute")
    parser.add_argument("--project-path", default=None, help="Chemin du projet cible (Unity/Unreal/Godot/Fusion)")
    parser.add_argument("--input", dest="input_path", default=None, help="Fichier d'entrée")
    parser.add_argument("--output", dest="output_path", default=None, help="Fichier de sortie")
    parser.add_argument("--port", type=int, default=None, help="Port HTTP/RPC explicite")
    parser.add_argument("--launch-live", action="store_true", help="Démarrer le serveur live si disponible")
    parser.add_argument("--connector-only", action="store_true", help="Déployer uniquement le connecteur")
    parser.add_argument("--archive-url", default=None, help="URL archive portable")
    parser.add_argument("--archive-path", default=None, help="Chemin local archive portable")
    parser.add_argument("--sha256", default=None, help="Empreinte SHA-256 attendue")
    parser.add_argument("--ephemeral", action="store_true", help="Installer à la volée si absent puis exécuter")
    parser.add_argument("--keep-installed", action="store_true", help="Conserver après --ephemeral")
    parser.add_argument("--no-purge-connector", action="store_true", help="Conserver les connecteurs à la désinstallation")
    parser.add_argument("--mission-id", default=None, help="Identifiant de mission pour la traçabilité")
    parser.add_argument("--fast", action="store_true", help="Découverte rapide sans sondage version")
    args = parser.parse_args(argv)

    mgr = DCCBridgeManager(workspace=args.workspace)
    output: Any
    if args.discover:
        output = {"ok": True, "apps": mgr.discover_all(fast=args.fast, record_audit=True, mission_id=args.mission_id)}
    elif args.inspect:
        output = {"ok": True, "app": mgr.inspect_app(args.inspect, fast=args.fast)}
    elif args.connect:
        output = mgr.connect_app(
            args.connect,
            project_path=args.project_path,
            port=args.port,
            launch_live=args.launch_live,
            mission_id=args.mission_id,
        )
    elif args.execute:
        payload = json.loads(args.payload_json or "{}")
        output = mgr.execute_task(
            args.execute,
            args.task,
            payload=payload,
            project_path=args.project_path,
            input_path=args.input_path,
            output_path=args.output_path,
            ephemeral=args.ephemeral,
            keep_installed=args.keep_installed,
            mission_id=args.mission_id,
        )
    elif args.install:
        output = mgr.install_app(
            args.install,
            connector_only=args.connector_only,
            project_path=args.project_path,
            archive_url=args.archive_url,
            archive_path=args.archive_path,
            expected_sha256=args.sha256,
            mission_id=args.mission_id,
        )
    elif args.uninstall:
        output = mgr.uninstall_app(
            args.uninstall,
            purge_connector=not args.no_purge_connector,
            mission_id=args.mission_id,
        )
    elif args.audit:
        output = {
            "ok": True,
            "chain": mgr.verify_audit_chain(),
            "entries": mgr.read_audit_entries(mission_id=args.mission_id, limit=50),
            "summary": mgr.format_user_traceability_summary(mission_id=args.mission_id),
        }
    else:
        output = {"ok": True, "summary": mgr.runtime_summary(fast=True)}

    sys.stdout.write(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
