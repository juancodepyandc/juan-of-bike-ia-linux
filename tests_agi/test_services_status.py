from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from flask import Flask
import requests


class ServicesStatusTests(unittest.TestCase):
    def test_each_upstream_must_return_success(self):
        bridge = SimpleNamespace(OLLAMA_URL="http://ollama", COMFYUI_URL="http://comfy")
        path = Path(__file__).resolve().parents[1] / "application/routes/status_bp_routes.py"
        with patch.dict(sys.modules, {"bridge_server": bridge}):
            routes = runpy.run_path(str(path))
        app = Flask(__name__)
        app.register_blueprint(routes["status_bp"])
        with app.test_client() as client:
            for ollama, comfy, expected in [
                (200, 204, (True, True)),
                (503, 200, (False, True)),
                (302, 401, (False, False)),
                (requests.Timeout(), 200, (False, True)),
            ]:
                with self.subTest(ollama=ollama, comfy=comfy):
                    results = [
                        value if isinstance(value, Exception) else SimpleNamespace(status_code=value)
                        for value in (ollama, comfy)
                    ]
                    with patch.object(requests, "get", side_effect=results) as get:
                        response = client.get("/api/services/status")
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.get_json(), dict(bridge=True, ollama=expected[0], comfyui=expected[1]))
                    self.assertTrue(all(not call.kwargs["allow_redirects"] for call in get.call_args_list))
