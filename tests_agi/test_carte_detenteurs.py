"""Quand la carte n'est pas rendue avant la forme, la génération nomme qui la tient (lecture seule)."""
from __future__ import annotations

import os
import subprocess
import types

import aurora_3d_pipeline as p


def test_les_detenteurs_sont_nommes_le_plus_gros_d_abord(monkeypatch):
    sortie = "123, /usr/bin/ollama, 900\n%d, /venv/bin/python, 5400\nN/A, x, y\n" % os.getpid()
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout=sortie, returncode=0))
    d = p._detenteurs_de_la_carte()
    assert [x["nom"] for x in d] == ["ce_processus", "ollama"] and d[0]["mo"] == 5400


def test_une_carte_non_rendue_dit_ses_detenteurs_dans_l_audit(monkeypatch, capsys):
    monkeypatch.setenv("AURORA_VRAM_WAIT_S", "0")
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(p, "_detenteurs_de_la_carte", lambda: [{"pid": 7, "nom": "llama-server", "mo": 5000}])
    monkeypatch.setattr(p.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("hors ligne")))
    audit: list = []
    p._free_gpu_before_shape(audit)
    assert audit[-1]["detenteurs"] == [{"pid": 7, "nom": "llama-server", "mo": 5000}]
    assert "llama-server (pid 7, 5000 Mo)" in capsys.readouterr().out
