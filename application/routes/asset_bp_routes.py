from flask import Blueprint, request, jsonify, Response, send_file, current_app, abort, g, stream_with_context
import os, subprocess, threading, time, datetime, json, sys, platform, pathlib, shutil, requests, uuid, re, psutil
import urllib.request as _urllib_req
from bridge_server import WORKSPACE, sortie_module, _proxy, _clean_headers, COMFYUI_PATH, COMFYUI_PORT, OLLAMA_URL, COMFYUI_URL

asset_bp = Blueprint('asset_bp', __name__)

from application.engineering_api import register_engineering_routes
register_engineering_routes(asset_bp, WORKSPACE)
from application.engineering_assembly_api import register_assembly_routes
register_assembly_routes(asset_bp, WORKSPACE)

from application.persistent_workspace_api import register_workspace_routes
from bridge_server import _request_is_local_loopback, _admin_ok, _ext_auth, resolve_node_exe
register_workspace_routes(asset_bp, WORKSPACE, local=_request_is_local_loopback,
                          admin=_admin_ok, extension=_ext_auth, node=resolve_node_exe)

from application.device_pairing import register_device_routes
register_device_routes(asset_bp,WORKSPACE,local=_request_is_local_loopback)
from application.engineering_design_api import register_design_routes
from bridge_server import _ext_default_model
register_design_routes(asset_bp,WORKSPACE,local=_request_is_local_loopback,extension=_ext_auth,model_default=lambda:_ext_default_model(task="engineering"))

from application.projects_api import register_project_routes
def _lance_par_le_pont(process) -> bool:
    """Un travail lancé par le pont porte AURORA_BRIDGE_JOB, hérité par ses sous-processus.

    15/11/2026 : les serveurs MCP résidents (python-services/aurora_3d_mcp.py) suffisaient à faire
    croire qu'une génération tournait encore ; une réservation expirée n'était alors jamais libérée
    et toute nouvelle génération 3D restait « en file » derrière elle. Environnement illisible :
    on reste prudent et on compte le processus comme un travail.
    """
    try:
        return bool(process.environ().get('AURORA_BRIDGE_JOB'))
    except (psutil.AccessDenied, psutil.ZombieProcess):
        return True


def _frontend_workers_idle():
    try:
        from routes.python_bp_routes import _python_jobs, _python_jobs_lock, _python_job_processes
        with _python_jobs_lock:
            if _python_job_processes or any(j.get('status') in {'queued','running'} or
                    (j.get('cancelRequested') and not j.get('finishedAt')) for j in _python_jobs.values()):
                return False
        # The job registry disappears on bridge restart; detached workers do not.
        services = pathlib.Path(WORKSPACE, 'python-services').resolve()
        for process in psutil.process_iter(['pid','cmdline','status']):
            if process.info['pid'] == os.getpid() or process.info['status'] == psutil.STATUS_ZOMBIE:
                continue
            args = process.info['cmdline'] or []
            if not args or not pathlib.Path(args[0]).name.lower().startswith('python'):
                continue
            for arg in args[1:]:
                if arg.endswith('.py'):
                    try:
                        script = pathlib.Path(arg)
                        if not script.is_absolute():script = pathlib.Path(process.cwd()) / script
                        if script.resolve().is_relative_to(services) and _lance_par_le_pont(process):return False
                    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                        return False
        queue = requests.get(COMFYUI_URL + '/queue', timeout=3).json()
        return not queue.get('queue_running') and not queue.get('queue_pending')
    except Exception:
        return False
register_project_routes(asset_bp,allowed=lambda:_request_is_local_loopback() or _admin_ok() or _ext_auth()[0],work_idle=_frontend_workers_idle)

from application.code_skills_api import register_code_skills_routes
register_code_skills_routes(asset_bp, WORKSPACE, allowed=lambda: _request_is_local_loopback() or _admin_ok() or _ext_auth()[0])

from application.asset_access import public_generated_asset

def _asset_read_allowed(candidate):
    manager=globals().get('_storage_manager')
    cold=manager.cold_root if manager is not None and manager.cold_mounted() else None
    return public_generated_asset(candidate,WORKSPACE,COMFYUI_PATH,cold) or _request_is_local_loopback() or _admin_ok() or _ext_auth()[0]

# =====================================================================
#  Asset serving — pour telecharger les images generees sur le tel
# =====================================================================

def _resoudre_chemin_workspace(brut):
    """Rend un chemin ABSOLU existant, ou None.

    `/api/upload` renvoie un chemin RELATIF au workspace (`os.path.relpath`),
    mais les routes qui le consommaient testaient `os.path.isfile()` dessus tel
    quel: ca ne marchait que si le pont avait ete lance depuis le workspace.
    Sinon, « introuvable » alors que le fichier etait bien la — signale le
    03/09 sur le detourage. On essaie l'absolu, puis relatif au workspace.
    """
    brut = (str(brut or "")).strip()
    if not brut:
        return None
    for cand in (brut, os.path.join(WORKSPACE, brut.lstrip("/\\"))):
        if os.path.isfile(cand):
            return os.path.abspath(cand)
    return None


@asset_bp.route("/api/3d/select-subject", methods=["POST"])
def three_d_select_subject():
    """31/07 (demande Juan): isoler le SUJET sur la photo avant reconstruction.

    Modes: auto (detourage du sujet principal), clic {x,y}, cadre
    {x0,y0,x1,y1} — coordonnees normalisees 0..1. Rend un PNG RGBA detoure
    dans output/context/ et son chemin (le meme circuit que les pieces
    jointes).
    """
    from routes.python_bp_routes import _build_python_env
    data = request.get_json(silent=True) or {}
    image_path = _resoudre_chemin_workspace(data.get("image_path"))
    if not image_path:
        return jsonify({"ok": False, "error": "image_path introuvable: %s"
                        % (data.get("image_path") or "")}), 400
    sortie = os.path.join(WORKSPACE, "output", "context",
                          "sujet_%d.png" % int(time.time() * 1000))
    cmd = [sys.executable,
           os.path.join(WORKSPACE, "python-services", "selection_sujet.py"),
           "--image", image_path, "--sortie", sortie]
    clic = data.get("clic")
    cadre = data.get("cadre")
    if isinstance(cadre, (list, tuple)) and len(cadre) == 4:
        cmd += ["--cadre", ",".join(str(float(v)) for v in cadre)]
    elif isinstance(clic, (list, tuple)) and len(clic) == 2:
        cmd += ["--clic", ",".join(str(float(v)) for v in clic)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300,
                              env=_build_python_env())
        for line in reversed((proc.stdout or "").splitlines()):
            line = line.strip()
            if line.startswith("{"):
                res = json.loads(line)
                if res.get("ok"):
                    res["url"] = "/api/asset/" + os.path.relpath(sortie, WORKSPACE)
                return jsonify(res)
        return jsonify({"ok": False,
                        "error": (proc.stderr or "selection sans sortie")[-300:]}), 500
    except subprocess.TimeoutExpired:
        return jsonify({"ok": False, "error": "selection trop longue (300 s)"}), 504


@asset_bp.route("/aurora_viewer.html")
def aurora_viewer_page():
    # 31/07 (audit): le viewer de fin de run pointait sur un serveur 3009
    # que RIEN ne demarrait — ecran noir garanti apres chaque generation.
    # Le bridge le sert lui-meme, plus aucun serveur a lancer a la main.
    return send_file(os.path.join(WORKSPACE, "aurora_viewer.html"),
                     mimetype="text/html", conditional=True)


@asset_bp.route("/api/asset/<path:filepath>")
def serve_asset(filepath):
    """Sert un fichier genere (image, audio, etc.) pour le telephone."""
    # Chercher dans les repertoires de sortie connus
    cold_gallery_candidate = None
    if filepath.startswith("aurora-models/outputs/videos/"):
        gallery_name = pathlib.PurePosixPath(filepath).name
        if gallery_name == filepath.removeprefix("aurora-models/outputs/videos/"):
            manager = globals().get("_storage_manager")
            if manager is not None and manager.cold_mounted():
                cold_gallery_candidate = str(manager.cold_root / "outputs" / "videos" / gallery_name)
    # iter32 (quête 10/10): si un client envoie un chemin absolu
    # (…/application/output/3d/…) sans slash initial (Flask l'enlève), on
    # réduit en chemin relatif « output/… » pour matcher les candidats.
    normalized = filepath
    if os.sep + "application" + os.sep + "output" + os.sep in filepath:
        normalized = filepath.split(os.sep + "application" + os.sep + "output" + os.sep, 1)[1]
    elif "application/output/" in filepath:
        normalized = filepath.split("application/output/", 1)[1]

    candidates = [
        cold_gallery_candidate,
        os.path.join(WORKSPACE, filepath),
        os.path.join(WORKSPACE, "output", filepath),
        os.path.join(WORKSPACE, "temp", filepath),
        os.path.join(WORKSPACE, normalized),
        os.path.join(WORKSPACE, "output", normalized),
        filepath,  # chemin absolu direct
    ]
    denied=False
    for candidate in candidates:
        if not candidate:continue
        resolved=pathlib.Path(candidate).resolve()
        if not _asset_read_allowed(resolved):denied=True;continue
        if resolved.is_file():return send_file(resolved)
    if denied:return jsonify(error='forbidden_public',detail='Connectez cet appareil pour accéder à ce fichier.'),403
    abort(404)


@asset_bp.route("/api/download/<path:filepath>")
def download_asset(filepath):
    """Telecharger un fichier genere avec Content-Disposition attachment (force le telechargement sur mobile)."""
    candidates = [
        os.path.join(WORKSPACE, filepath),
        os.path.join(WORKSPACE, "output", filepath),
        os.path.join(WORKSPACE, "temp", filepath),
        filepath,
    ]
    denied=False
    for candidate in candidates:
        resolved=pathlib.Path(candidate).resolve()
        if not _asset_read_allowed(resolved):denied=True;continue
        if resolved.is_file():return send_file(resolved,as_attachment=True,download_name=resolved.name)
    if denied:return jsonify(error='forbidden_public',detail='Connectez cet appareil pour accéder à ce fichier.'),403
    abort(404)


@asset_bp.route("/api/generated-files")
def list_generated_files():
    """Liste tous les fichiers generes (images, videos, audio, 3D) pour le telephone."""
    files = []
    search_dirs = [
        os.path.join(WORKSPACE, "output"),
        os.path.join(WORKSPACE, "temp"),
    ]
    extensions = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.mp4', '.webm', '.wav', '.mp3', '.obj', '.glb', '.gltf'}
    for search_dir in search_dirs:
        if not os.path.isdir(search_dir):
            continue
        for root, _dirs, filenames in os.walk(search_dir):
            for fname in filenames:
                if os.path.splitext(fname)[1].lower() in extensions:
                    full = os.path.join(root, fname)
                    rel = os.path.relpath(full, WORKSPACE).replace("\\", "/")
                    stat = os.stat(full)
                    files.append({
                        "name": fname,
                        "path": rel,
                        "size": stat.st_size,
                        "modified": stat.st_mtime,
                        "type": os.path.splitext(fname)[1].lower().lstrip("."),
                    })
    files.sort(key=lambda f: f["modified"], reverse=True)
    return jsonify(files[:100])


@asset_bp.route("/api/image/persist", methods=["POST"])
def persist_generated_image():
    """Sauvegarde un rendu d'image dans output/image/creations/ ou output/image/modifications/."""
    import json
    import shutil
    from urllib.parse import quote
    data = request.get_json(silent=True) or {}
    raw_filename = os.path.basename(str(data.get("filename", "")))
    data_url = str(data.get("data_url", "")).strip()
    if not raw_filename and data_url.startswith("data:image/"):
        raw_filename = "creation.png"
    if not raw_filename or not raw_filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
        return jsonify({"ok": False, "error": "Nom de fichier image invalide."}), 400

    mode_raw = str(data.get("mode", "creation")).strip().lower()
    is_mod = bool(data.get("is_modification")) or (mode_raw not in {"", "creation", "new", "text2img"})
    folder_name = "modifications" if is_mod else "creations"
    prompt_text = str(data.get("prompt", "")).strip()
    slug = re.sub(r"[^a-z0-9]+", "_", prompt_text.lower()).strip("_")[:42] or ("modification" if is_mod else "creation")
    ts_str = time.strftime("%Y-%m-%d_%H%M%S")
    target_dir = os.path.join(WORKSPACE, "output", "image", folder_name)
    os.makedirs(target_dir, exist_ok=True)
    ext = os.path.splitext(raw_filename)[1].lower() or ".png"
    dest_name = f"{ts_str}_{slug}{ext}"
    dest_path = os.path.join(target_dir, dest_name)

    copied = False
    candidates = [
        os.path.join(COMFYUI_PATH or "", "output", raw_filename),
        os.path.join(os.path.dirname(WORKSPACE), "modele", "comfyui", "comfyui", "output", raw_filename),
        os.path.join(os.path.dirname(WORKSPACE), "modele", "comfyui", "output", raw_filename),
    ]
    for cand in candidates:
        if cand and os.path.isfile(cand):
            shutil.copy2(cand, dest_path)
            copied = True
            break

    if not copied and data_url.startswith("data:image/") and "," in data_url:
        try:
            import base64
            with open(dest_path, "wb") as f:
                f.write(base64.b64decode(data_url.split(",", 1)[1]))
            copied = True
        except Exception:
            pass

    if not copied:
        try:
            import urllib.request
            comfy_url = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")
            with urllib.request.urlopen(f"{comfy_url}/view?filename={quote(raw_filename)}&type=output", timeout=8) as resp:
                if resp.status == 200:
                    with open(dest_path, "wb") as f:
                        f.write(resp.read())
                    copied = True
        except Exception:
            pass

    if copied:
        try:
            meta_path = os.path.splitext(dest_path)[0] + ".json"
            with open(meta_path, "w", encoding="utf-8") as mf:
                json.dump({
                    "filename": dest_name,
                    "source_filename": raw_filename,
                    "prompt": prompt_text,
                    "mode": mode_raw or "creation",
                    "folder": folder_name,
                    "is_modification": is_mod,
                    "session_id": str(data.get("sessionId", "general")),
                    "context": str(data.get("context", "ui")),
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }, mf, ensure_ascii=False, indent=2)
        except OSError:
            pass
        saved_rel = f"output/image/{folder_name}/{dest_name}"
        return jsonify({
            "ok": True,
            "copied": True,
            "folder": folder_name,
            "path": saved_rel,
            "saved_rel": saved_rel,
            "saved_path": dest_path,
            "filename": dest_name,
        })

    return jsonify({"ok": False, "error": "Fichier source introuvable"}), 404


def _extraire_octets_image_cutout(data, files):
    """Résout les octets d'entrée pour /api/image/cutout (upload, data_url, image_path ou filename)."""
    import base64
    from urllib.parse import quote
    upload_f = (files.get("file") or files.get("image")) if files else None
    if upload_f is not None:
        raw = upload_f.read()
        if raw:
            return raw, upload_f.filename or "upload.png"

    data_url = str(data.get("data_url", "")).strip()
    if data_url.startswith("data:image/") and "," in data_url:
        try:
            raw = base64.b64decode(data_url.split(",", 1)[1])
            if raw:
                return raw, str(data.get("filename") or "image.png")
        except Exception:
            pass

    image_path = _resoudre_chemin_workspace(data.get("image_path"))
    if image_path:
        try:
            with open(image_path, "rb") as f:
                return f.read(), os.path.basename(image_path)
        except OSError:
            pass

    raw_filename = os.path.basename(str(data.get("filename", "")))
    if raw_filename:
        candidates = [
            os.path.join(WORKSPACE, "output", raw_filename),
            os.path.join(COMFYUI_PATH or "", "output", raw_filename),
            os.path.join(os.path.dirname(WORKSPACE), "modele", "comfyui", "comfyui", "output", raw_filename),
            os.path.join(os.path.dirname(WORKSPACE), "modele", "comfyui", "output", raw_filename),
        ]
        for cand in candidates:
            if cand and os.path.isfile(cand):
                with open(cand, "rb") as f:
                    return f.read(), raw_filename
        try:
            comfy_url = (COMFYUI_URL or "http://127.0.0.1:8188").rstrip("/")
            with _urllib_req.urlopen(f"{comfy_url}/view?filename={quote(raw_filename)}&type=output", timeout=10) as resp:
                if resp.status == 200:
                    return resp.read(), raw_filename
        except Exception:
            pass

    return None, None


_CUTOUT_SESSIONS = {}
_CUTOUT_SESSIONS_LOCK = threading.Lock()


def _get_cpu_cutout_session(rembg_mod, model_name):
    with _CUTOUT_SESSIONS_LOCK:
        sess = _CUTOUT_SESSIONS.get(model_name)
        if sess is None:
            sess = rembg_mod.new_session(model_name, providers=["CPUExecutionProvider"])
            _CUTOUT_SESSIONS[model_name] = sess
        return sess


@asset_bp.route("/api/image/cutout", methods=["POST"])
def image_cutout():
    """Détourage PNG transparent haute qualité (CPU) via photo_rectifier.detourer_sujet_intelligent ou fallback rembg."""
    import base64
    import io
    import tempfile
    from PIL import Image

    data = request.get_json(silent=True) or {}
    if not data and request.form:
        data = dict(request.form)
    raw_bytes, src_name = _extraire_octets_image_cutout(data, request.files)
    if not raw_bytes:
        return jsonify({"ok": False, "error": "Image source manquante ou introuvable."}), 400

    prompt_text = str(data.get("prompt", "")).strip()
    slug = re.sub(r"[^a-z0-9]+", "_", prompt_text.lower()).strip("_")[:36] or "cutout"
    ts_str = time.strftime("%Y-%m-%d_%H%M%S")
    target_dir = os.path.join(WORKSPACE, "output", "image", "cutouts")
    os.makedirs(target_dir, exist_ok=True)
    dest_name = f"{ts_str}_{slug}_{uuid.uuid4().hex[:6]}.png"
    dest_path = os.path.join(target_dir, dest_name)

    rgba_bytes = None
    engine_used = "rembg"

    # 1. Essai prioritaire via photo_rectifier.detourer_sujet_intelligent (sans importer si absent)
    try:
        py_services = os.path.join(WORKSPACE, "python-services")
        if py_services not in sys.path:
            sys.path.insert(0, py_services)
        import photo_rectifier  # type: ignore[import-not-found]
        fn = getattr(photo_rectifier, "detourer_sujet_intelligent", None)
        if callable(fn):
            with tempfile.NamedTemporaryFile(suffix=".png", dir=target_dir, delete=False) as tf_in:
                src_tmp = tf_in.name
                tf_in.write(raw_bytes)
            try:
                res_pr = fn(src_tmp)
            except TypeError:
                img_in = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
                res_pr = fn(img_in)
            finally:
                try:
                    os.unlink(src_tmp)
                except OSError:
                    pass

            if isinstance(res_pr, (bytes, bytearray)) and res_pr:
                rgba_bytes = bytes(res_pr)
                engine_used = "photo_rectifier.detourer_sujet_intelligent"
            elif isinstance(res_pr, Image.Image):
                buf = io.BytesIO()
                res_pr.convert("RGBA").save(buf, format="PNG")
                rgba_bytes = buf.getvalue()
                engine_used = "photo_rectifier.detourer_sujet_intelligent"
            elif isinstance(res_pr, str) and os.path.isfile(res_pr):
                with open(res_pr, "rb") as rf:
                    rgba_bytes = rf.read()
                engine_used = "photo_rectifier.detourer_sujet_intelligent"
            elif isinstance(res_pr, dict):
                cand_path = res_pr.get("path") or res_pr.get("output_path")
                if cand_path and os.path.isfile(str(cand_path)):
                    with open(str(cand_path), "rb") as rf:
                        rgba_bytes = rf.read()
                    engine_used = "photo_rectifier.detourer_sujet_intelligent"
                elif isinstance(res_pr.get("image"), Image.Image):
                    buf = io.BytesIO()
                    res_pr["image"].convert("RGBA").save(buf, format="PNG")
                    rgba_bytes = buf.getvalue()
                    engine_used = "photo_rectifier.detourer_sujet_intelligent"
    except Exception:
        rgba_bytes = None

    # 2. Fallback gracieux sur rembg (exécution CPU pour ne pas saturer la VRAM FLUX)
    if not rgba_bytes:
        try:
            import rembg  # type: ignore[import-not-found]
            img_in = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
            session = None
            for model_name in ("birefnet-general", "isnet-general-use", "u2net"):
                try:
                    session = _get_cpu_cutout_session(rembg, model_name)
                    engine_used = f"rembg:{model_name}"
                    break
                except Exception:
                    session = None
            img_out = rembg.remove(img_in, session=session) if session is not None else rembg.remove(img_in)
            if isinstance(img_out, (bytes, bytearray)):
                rgba_bytes = bytes(img_out)
            else:
                buf = io.BytesIO()
                img_out.convert("RGBA").save(buf, format="PNG")
                rgba_bytes = buf.getvalue()
        except Exception as exc:
            return jsonify({"ok": False, "error": f"Détourage impossible : {exc}"}), 500

    # Normalise en PNG RGBA véritable avec mesure alpha
    try:
        out_img = Image.open(io.BytesIO(rgba_bytes)).convert("RGBA")
        out_buf = io.BytesIO()
        out_img.save(out_buf, format="PNG")
        final_png = out_buf.getvalue()
        with open(dest_path, "wb") as wf:
            wf.write(final_png)
        w_out, h_out = out_img.size
        alpha_extrema = out_img.getchannel("A").getextrema()
        has_alpha = bool(alpha_extrema and alpha_extrema[0] < 255)
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Sortie PNG RGBA invalide : {exc}"}), 500

    rel_path = os.path.relpath(dest_path, WORKSPACE).replace("\\", "/")
    data_url_out = "data:image/png;base64," + base64.b64encode(final_png).decode("ascii")
    return jsonify({
        "ok": True,
        "engine": engine_used,
        "source_filename": src_name,
        "filename": dest_name,
        "path": rel_path,
        "url": f"/api/asset/{rel_path}",
        "width": int(w_out),
        "height": int(h_out),
        "has_alpha": has_alpha,
        "data_url": data_url_out,
    })


