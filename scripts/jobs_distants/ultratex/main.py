"""UltraTex (albédo puis métal/rugosité) à distance, sans déchargement, mêmes poids que le poste.

Poids, tous publics et vérifiés par SHA-256 contre le poste (aucun jeton transmis) :
- FLUX.2-klein-base-9B et LoRA UltraTex albédo et MR : dépôt public Comfy-Org/UltraTex sur Hugging Face (mêmes octets
  que le poste ; le dépôt Yibo-Zhang/UltraTex a quitté modelscope.cn le 06/12/2026) ;
- décodeur : Yibo-Zhang/UltraTex sur modelscope.ai, où le dépôt a été déplacé ;
- VAE : Comfy-Org/Flux-2-Dev (format diffusers, même source que le poste), convertie au format BFL par le même
  script que sur le poste, puis vérifiée par SHA-256 contre la conversion du poste ;
- Qwen3-8B : Qwen/Qwen3-8B, révision du poste.
Entrées : G-buffer de `ultratex_entree` (entrees/<objet>_2048 et eval.json). Arguments : tâches (défaut albedo,mr).
"""
import hashlib, json, os, shutil, subprocess, sys, threading, time, urllib.request
from pathlib import Path

ICI = Path(__file__).resolve().parent
COMFY = ("Comfy-Org/UltraTex", "42368baa82740df7888146a94989eb9f566651bd")
POIDS_HF = [  # (fichier du dépôt Comfy-Org, destination relative à la racine UltraTex ou au dossier temporaire, sha256)
    ("diffusion_models/flux-2-klein-base-9b_bf16.safetensors", "base/flux-2-klein-base-9b.safetensors",
     "4a54fad7f5f741b99eee217198daac20b8d8e515e2a1f5b064fd51cf074f95bd"),
    ("loras/ultratex_flux2_klein_9b_albedo_lora_bf16.safetensors", "checkpoints/flux2/lora/dit_lora.safetensors",
     "3b1915177a81bc2ab43f501355bf39113df0128e6cbc6fedf8b8621d5e06a01c"),
    ("loras/ultratex_flux2_klein_9b_metallic_roughness_lora_bf16.safetensors",
     "checkpoints/flux2_mr/lora/dit_lora.safetensors",
     "13e94f5a30a789b1e3e76d8c96cbba5f52fb2f68411e56377f382e145da23fc1"),
]
DECODEUR = ("https://www.modelscope.ai/api/v1/models/Yibo-Zhang/UltraTex/repo?Revision=master&FilePath=flux2/decoder.pt",
            "checkpoints/flux2/decoder.pt", "981dc4c52481687c6da4e6211617615a2b2bcc33456e1953ee6c5478aa00025b")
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
    import urllib.error
    for essai in range(4):
        try:
            with urllib.request.urlopen(url, timeout=120) as r, open(cible, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 24)
            break
        except urllib.error.HTTPError as erreur:
            # Une réponse 4xx ne changera pas au prochain essai (06/12/2026 : dépôt déplacé, 404 retentés 24 min).
            if 400 <= erreur.code < 500:
                raise RuntimeError("téléchargement refusé (%d) : %s" % (erreur.code, url)) from erreur
            if essai == 3:
                raise
            print("téléchargement interrompu (%s), nouvel essai" % erreur, flush=True)
            time.sleep(10 * (essai + 1))
        except Exception as erreur:  # noqa: BLE001 - coupure réseau : nouvel essai, puis l'erreur remonte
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
    from huggingface_hub import get_hf_file_metadata, hf_hub_download, hf_hub_url, snapshot_download
    # Contrôle avant tout gros téléchargement : chaque source répond, sinon échec immédiat avec la source fautive.
    for fichier, _, _ in POIDS_HF:
        get_hf_file_metadata(hf_hub_url(COMFY[0], fichier, revision=COMFY[1]))
    import urllib.error
    try:
        urllib.request.urlopen(urllib.request.Request(DECODEUR[0], method="HEAD"), timeout=60).close()
    except urllib.error.HTTPError as erreur:
        if 400 <= erreur.code < 500 and erreur.code != 405:
            raise RuntimeError("source du décodeur refusée (%d) : %s" % (erreur.code, DECODEUR[0])) from erreur
    rapport["etapes"]["sources_verifiees_s"] = round(time.time() - t, 1)
    fils, erreurs = [], []

    def depuis_hf(fichier, dest, attendu):
        cible = (temp / dest) if dest.startswith("base/") else (racine / dest)
        f = Path(hf_hub_download(COMFY[0], fichier, revision=COMFY[1], cache_dir=str(temp / "hf")))
        if sha(f) != attendu:
            raise RuntimeError("poids différents du poste : %s" % fichier)
        cible.parent.mkdir(parents=True, exist_ok=True)
        if cible.exists() or cible.is_symlink():
            cible.unlink()
        cible.symlink_to(f)

    for fichier, dest, attendu in POIDS_HF:
        fils.append(threading.Thread(target=_garde, args=(depuis_hf, erreurs, fichier, dest, attendu)))
    fils.append(threading.Thread(target=_garde, args=(telecharger, erreurs, DECODEUR[0], racine / DECODEUR[1],
                                                      DECODEUR[2])))
    for f in fils:
        f.start()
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
