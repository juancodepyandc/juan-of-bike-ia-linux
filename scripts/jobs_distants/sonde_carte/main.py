"""Sonde d'accélérateur distant : nom, mémoire, capacité de calcul et bf16/fp8 natifs mesurés (matmul exact)."""
import json, os, subprocess, time
from pathlib import Path
import torch

r = {"machine": os.environ.get("AURORA_DISTANT"), "cartes": []}
r["nvidia_smi"] = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                                 capture_output=True, text=True).stdout.strip()
for i in range(torch.cuda.device_count()):
    p = torch.cuda.get_device_properties(i)
    c = {"nom": p.name, "memoire_gio": round(p.total_memory / 2 ** 30, 2), "capacite": "%d.%d" % (p.major, p.minor),
         "bf16_natif": p.major >= 8, "fp8_natif": (p.major, p.minor) >= (8, 9)}
    a = torch.randn(4096, 4096, device=i, dtype=torch.bfloat16)
    torch.cuda.synchronize(i); t = time.time()
    for _ in range(20):
        a @ a
    torch.cuda.synchronize(i)
    c["tflops_bf16_mesures"] = round(20 * 2 * 4096 ** 3 / (time.time() - t) / 1e12, 1)
    r["cartes"].append(c)
Path(os.environ["AURORA_SORTIES"]).mkdir(parents=True, exist_ok=True)
Path(os.environ["AURORA_SORTIES"], "sonde.json").write_text(json.dumps(r, indent=1))
print(json.dumps(r))
