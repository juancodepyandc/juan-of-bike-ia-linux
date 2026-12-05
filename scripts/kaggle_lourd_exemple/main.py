"""Job d'exemple de kaggle_lourd.py : prouve que chaque voie marche (carte(s), poids HF, entrées, pip, sorties).

Il lit un maillage des entrées, le subdivise et calcule sur la carte la distance de chaque sommet au plus proche des
autres, mesure le débit fp16 et la bande passante mémoire de chaque carte, charge des poids Hugging Face sur la carte, puis écrit un GLB et un JSON.
"""
import json, os, time
from pathlib import Path

import torch
import trimesh

entrees, sorties, poids = (Path(os.environ[k]) for k in ("AURORA_ENTREES", "AURORA_SORTIES", "AURORA_POIDS"))
rapport = {"ou": os.environ.get("AURORA_DISTANT"), "cartes": []}
for i in range(torch.cuda.device_count()):
    dev = torch.device("cuda", i)
    a = torch.randn(8192, 8192, device=dev, dtype=torch.float16)
    for _ in range(3):                      # échauffement : cuBLAS choisit ses noyaux hors de la mesure
        a @ a
    torch.cuda.synchronize(dev)
    t0 = time.time()
    for _ in range(20):
        a @ a
    torch.cuda.synchronize(dev)
    tflops = 20 * 2 * 8192 ** 3 / (time.time() - t0) / 1e12
    b = torch.empty(256 * 1024 ** 2, device=dev, dtype=torch.float32)       # 1 Gio, copié 20 fois
    c = torch.empty_like(b)
    c.copy_(b)
    torch.cuda.synchronize(dev)
    t0 = time.time()
    for _ in range(20):
        c.copy_(b)
    torch.cuda.synchronize(dev)
    bande = 20 * 2 * b.numel() * 4 / (time.time() - t0) / 1e9                # lecture + écriture
    del a, b, c
    torch.cuda.empty_cache()
    props = torch.cuda.get_device_properties(i)
    rapport["cartes"].append({"nom": props.name, "memoire_go": round(props.total_memory / 1024 ** 3, 1),
                              "fp16_tflops": round(tflops, 1), "bande_go_s": round(bande)})
    print("carte", rapport["cartes"][-1], flush=True)

maillage = trimesh.load(entrees / "maillages" / "cube.obj", force="mesh")
for _ in range(5):
    maillage = maillage.subdivide()
v = torch.tensor(maillage.vertices, device="cuda" if torch.cuda.is_available() else "cpu", dtype=torch.float32)
d = torch.cdist(v, v)
d.fill_diagonal_(float("inf"))
rapport["maillage"] = {"sommets": int(v.shape[0]), "faces": int(len(maillage.faces)),
                       "plus_proche_moyen": float(d.min(dim=1).values.mean())}
maillage.export(sorties / "cube_subdivise.glb")

from transformers import AutoModelForCausalLM
depot = poids / "hf-internal-testing" / "tiny-random-gpt2"
modele = AutoModelForCausalLM.from_pretrained(depot).to(v.device)
sortie = modele(torch.tensor([[1, 2, 3]], device=v.device)).logits
rapport["hf"] = {"depot": str(depot.relative_to(poids)), "parametres": sum(p.numel() for p in modele.parameters()),
                 "logits": list(sortie.shape)}
(sorties / "rapport.json").write_text(json.dumps(rapport, indent=1, ensure_ascii=False))
print(json.dumps(rapport, ensure_ascii=False))
