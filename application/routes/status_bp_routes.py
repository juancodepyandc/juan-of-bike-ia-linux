import requests
from flask import Blueprint, jsonify
from bridge_server import OLLAMA_URL, COMFYUI_URL

status_bp = Blueprint('status_bp', __name__)

# =====================================================================
#  Services status
# =====================================================================

def _http_available(url):
    try:
        response = requests.get(url, timeout=3, allow_redirects=False)
        return 200 <= response.status_code < 300
    except requests.RequestException:
        return False


@status_bp.route("/api/services/status")
def services_status():
    return jsonify({
        "bridge": True,
        "ollama": _http_available(f"{OLLAMA_URL}/api/tags"),
        "comfyui": _http_available(f"{COMFYUI_URL}/system_stats"),
    })

