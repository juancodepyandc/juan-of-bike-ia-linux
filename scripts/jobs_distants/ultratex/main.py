"""UltraTex (albédo puis métal/rugosité) à distance, sans déchargement, mêmes poids que le poste.

Poids, tous publics et vérifiés par SHA-256 contre le poste (aucun jeton transmis) :
- FLUX.2-klein-base-9B : dépôt officiel black-forest-labs sur ModelScope (même fichier que le dépôt protégé de HF) ;
- LoRA UltraTex albédo et MR, décodeur : Yibo-Zhang/UltraTex sur ModelScope ;
- VAE : Comfy-Org/Flux-2-Dev (format diffusers, même source que le poste), convertie au format BFL par le même
  script que sur le poste, puis vérifiée par SHA-256 contre la conversion du poste ;
- Qwen3-8B : Qwen/Qwen3-8B, révision du poste.
Entrées : G-buffer de `ultratex_entree` (entrees/<objet>_2048 et eval.json). Arguments : tâches (défaut albedo,mr).
"""
import hashlib, json, os, shutil, subprocess, sys, threading, time, urllib.request
from pathlib import Path

ICI = Path(__file__).resolve().parent
MODELSCOPE = "https://www.modelscope.cn/api/v1/models/%s/repo?Revision=master&FilePath=%s"
POIDS_MS = [  # (dépôt ModelScope, fichier, destination relative à la racine UltraTex ou absolue, sha256)
    ("black-forest-labs/FLUX.2-klein-base-9B", "flux-2-klein-base-9b.safetensors", "base/flux-2-klein-base-9b.safetensors",
     "4a54fad7f5f741b99eee217198daac20b8d8e515e2a1f5b064fd51cf074f95bd"),
    ("Yibo-Zhang/UltraTex", "flux2/decoder.pt", "checkpoints/flux2/decoder.pt",
     "981dc4c52481687c6da4e6211617615a2b2bcc33456e1953ee6c5478aa00025b"),
    ("Yibo-Zhang/UltraTex", "flux2/lora/dit_lora.safetensors", "checkpoints/flux2/lora/dit_lora.safetensors",
     "3b1915177a81bc2ab43f501355bf39113df0128e6cbc6fedf8b8621d5e06a01c"),
    ("Yibo-Zhang/UltraTex", "flux2_mr/lora/dit_lora.safetensors", "checkpoints/flux2_mr/lora/dit_lora.safetensors",
     "13e94f5a30a789b1e3e76d8c96cbba5f52fb2f68411e56377f382e145da23fc1"),
]
VAE_SOURCE = ("Comfy-Org/Flux-2-Dev", "9630c1b4b6e690497ae0c19bb6b1b35d4ebedcb7", "split_files/vae/flux2-vae.safetensors",
              "d64f3a68e1cc4f9f4e29b6e0da38a0204fe9a49f2d4053f0ec1fa1ca02f9c4b5")
AE_POSTE = "26c72de0f7852baad57f23917b503954b00622ef9b34945cb73309e48dd79443"
QWEN = ("Qwen/Qwen3-8B", "b968826d9c46dd6066d109eabc6255188de91218")
PAQUETS = ["accelerate==1.11.0", "diffusers==0.30.1", "einops==0.8.0", "peft==0.19.1", "safetensors==0.7.0",
           "transformers==5.2.0", "huggingface_hub==1.4.1", "tokenizers==0.22.2", "opencv-python-headless==4.11.0.86",
           "tqdm==4.67.3", "pyyaml"]


def sha(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 24), b""):
            h.update(bloc)
    return h.hexdigest()


def telecharger(url, cible, attendu):
    cible.parent.mkdir(parents=True, exist_ok=True)
    if cible.exists() and sha(cible) == attendu:
        return
    for essai in range(4):
        try:
            with urllib.request.urlopen(url, timeout=120) as r, open(cible, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 24)
            break
        except Exception as erreur:  # noqa: BLE001 - nouvel essai, puis l'erreur remonte
            if essai == 3:
                raise
            print("téléchargement interrompu (%s), nouvel essai" % erreur, flush=True)
            time.sleep(10 * (essai + 1))
    if sha(cible) != attendu:
        raise RuntimeError("poids différents du poste : %s" % cible.name)


def main():
    t0 = time.time()
    taches = (sys.argv[1] if len(sys.argv) > 1 else "albedo,mr").split(",")
    entrees, sorties, temp = (Path(os.environ[k]) for k in ("AURORA_ENTREES", "AURORA_SORTIES", "AURORA_TEMP"))
    sorties.mkdir(parents=True, exist_ok=True)
    rapport = {"machine": os.environ.get("AURORA_DISTANT"), "etapes": {}, "taches": {}}
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *PAQUETS], check=True)
    rapport["etapes"]["paquets_s"] = round(time.time() - t0, 1)
    racine = ICI / "UltraTex"
    t = time.time()
    fils, erreurs = [], []
    for depot, fichier, dest, attendu in POIDS_MS:
        cible = (temp / dest) if dest.startswith("base/") else (racine / dest)
        fils.append(threading.Thread(target=_garde, args=(telecharger, erreurs, MODELSCOPE % (depot, fichier),
                                                          cible, attendu)))
    for f in fils:
        f.start()
    from huggingface_hub import hf_hub_download, snapshot_download
    vae = Path(hf_hub_download(VAE_SOURCE[0], VAE_SOURCE[2], revision=VAE_SOURCE[1], cache_dir=str(temp / "hf")))
    if sha(vae) != VAE_SOURCE[3]:
        raise RuntimeError("VAE source différente du poste")
    qwen = snapshot_download(QWEN[0], revision=QWEN[1], cache_dir=str(temp / "hf"))
    for f in fils:
        f.join()
    if erreurs:
        raise erreurs[0]
    ae = racine / "checkpoints/base/flux2/ae.safetensors"
    ae.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(ICI / "vae_diffusers_vers_bfl.py"), str(vae), str(ae), str(racine)], check=True)
    rapport["ae_identique_au_poste"] = sha(ae) == AE_POSTE
    if not rapport["ae_identique_au_poste"]:
        raise RuntimeError("conversion de la VAE différente du poste")
    rapport["etapes"]["poids_s"] = round(time.time() - t, 1)
    rapport["poids_identiques_au_poste"] = True
    # Entrées : eval.json pointe vers le dossier du poste ; on le réécrit vers la copie distante.
    travail = temp / "entree"
    if travail.exists():
        shutil.rmtree(travail)
    shutil.copytree(entrees, travail)
    evals = json.loads((travail / "eval.json").read_text())
    for e in evals:
        e["image_dir"] = str(travail / Path(e["image_dir"]).name)
    (travail / "eval.json").write_text(json.dumps(evals, indent=1))
    env = dict(os.environ, KLEIN_9B_BASE_MODEL_PATH=str(temp / "base/flux-2-klein-base-9b.safetensors"),
               AE_MODEL_PATH=str(ae), QWEN3_8B_PATH=qwen, ULTRATEX_RACINE=str(racine),
               PYTHONPATH=str(racine), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import torch
    rapport["carte"] = torch.cuda.get_device_name(0)
    rapport["torch"] = torch.__version__
    rapport["python"] = sys.version.split()[0]
    import numpy
    rapport["numpy"] = numpy.__version__
    for tache in taches:
        t = time.time()
        pics = {"carte_mio": 0}
        fin = threading.Event()

        def relever():
            while not fin.is_set():
                try:
                    m = int(subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                           capture_output=True, text=True).stdout.split()[0])
                    pics["carte_mio"] = max(pics["carte_mio"], m)
                except Exception:  # noqa: BLE001
                    pass
                fin.wait(2)

        th = threading.Thread(target=relever)
        th.start()
        # Grande carte (≥ 40 Gio) : le DiT tient entier, aucun bloc n'est déchargé (réserve 4 Gio pour les
        # activations à 2048). Carte de 16 Go (T4 de Kaggle) : réserve du poste (7 Gio), blocs déchargés en mémoire
        # vive par `ultratex_inference.Dechargement` ; bf16 émulé, calcul interne en fp32, sans perte.
        reserve = "4" if torch.cuda.get_device_properties(0).total_memory >= 40 * 2 ** 30 else "7"
        rapport["taches"].setdefault(tache, {})["reserve_gio"] = reserve
        p = subprocess.run([sys.executable, str(ICI / "ultratex_inference.py"), str(travail / "eval.json"),
                            str(sorties / tache), "--tache", tache, "--reserve-gio", reserve], env=env)
        fin.set()
        th.join()
        rapport["taches"][tache] |= {"code": p.returncode, "duree_s": round(time.time() - t, 1),
                                    "pic_carte_nvidia_smi_mio": pics["carte_mio"]}
        (sorties / "rapport.json").write_text(json.dumps(rapport, indent=1, ensure_ascii=False))
    rapport["duree_s"] = round(time.time() - t0, 1)
    (sorties / "rapport.json").write_text(json.dumps(rapport, indent=1, ensure_ascii=False))
    print(json.dumps(rapport, ensure_ascii=False))
    return 0 if all(v["code"] == 0 for v in rapport["taches"].values()) else 1


def _garde(fonction, erreurs, *args):
    try:
        fonction(*args)
    except Exception as e:  # noqa: BLE001
        erreurs.append(e)


if __name__ == "__main__":
    sys.exit(main())
