"""Exécuteur distant : au délai, tout le job s'arrête (sous-processus compris) et le reçu s'écrit quand même."""
import base64
import hashlib
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("kaggle_lourd", RACINE / "scripts" / "kaggle_lourd.py")
kl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kl)

# Le job écrit une sortie partielle, puis lance un sous-processus qui hérite du tuyau de sortie et dort bien au-delà du
# délai : c'est ce qui laissait l'exécuteur lire sans fin, sans reçu (06/12/2026).
JOB_PY = """import os, subprocess, sys, time
open(os.path.join(os.environ["AURORA_SORTIES"], "partiel.txt"), "w").write("ok")
print("depart", flush=True)
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3600)"])
time.sleep(3600)
"""


def test_arret_au_delai_tue_le_groupe_et_ecrit_le_recu(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    (job / "main.py").write_text(JOB_PY)
    (job / "job.json").write_text(json.dumps({"nom": "delai", "entree": "main.py", "accelerateur": "aucun"}))
    code, sha = kl.paquet_code(job)
    entete = {"nom": "delai", "entree": "main.py", "arguments": [], "pip": [], "hf": [], "duree_max_s": 61}
    source = (kl.AMORCE.replace("__JOB__", repr(entete)).replace("__PLATEFORME__", repr("kaggle"))
              .replace("__SHA__", repr(sha)).replace("__CODE__", repr(base64.b64encode(code).decode())))
    base = tmp_path / "distant"
    source = source.replace('Path("/kaggle/working/sorties")', repr(str(base / "sorties")).join(["Path(", ")"]))
    source = source.replace('Path("/tmp") if', repr(str(base)).join(["Path(", ") if"]))
    (tmp_path / "amorce.py").write_text(source)
    t0 = time.time()
    r = subprocess.run([sys.executable, str(tmp_path / "amorce.py")], capture_output=True, text=True, timeout=400)
    assert time.time() - t0 < 300, r.stdout[-2000:]
    recu = json.loads((base / "sorties" / "_aurora_recu.json").read_text())
    assert recu.get("arret_duree_max") is True
    assert "partiel.txt" in recu["fichiers"]
    assert hashlib.sha256(b"ok").hexdigest() == recu["fichiers"]["partiel.txt"]["sha256"]
