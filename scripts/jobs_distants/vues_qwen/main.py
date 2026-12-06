"""Vues d'angle Qwen-Image-Edit-2511 + LoRA « multiple angles » à distance, identiques au poste.

Même ComfyUI (commit du poste), mêmes quatre fichiers de poids (dépôts et révisions du cache du poste, SHA-256
vérifiés : ce sont les noms des blobs LFS), même graphe et mêmes graines (`vues_angles_qwen.generer`, graine 42 +
azimut), puis même détourage processeur (`photo_rectifier`, modèles ONNX vérifiés). Les modules du poste
(vues_angles_qwen, comfy_client et ses deux dépendances, photo_rectifier) sont copiés au moment de l'envoi.

Arguments : azimuts séparés par des virgules (défaut 90,270). Entrée : face.png. Sorties : vue_<az>_brute.png,
vue_<az>.png, vues.json, rapport.json.
"""
import hashlib, json, os, shutil, subprocess, sys, time, urllib.request
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
COMMIT_COMFY = "985fb9d6"
POIDS = [  # (dépôt, révision, chemin dans le dépôt, dossier ComfyUI, sha256)
    ("Comfy-Org/Qwen-Image-Edit_ComfyUI", "f68ace85e60b4a02a323e394253731947657b7d2",
     "split_files/diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors", "diffusion_models",
     "c9fdc158e46d3b61ef75f21ae866ca2fe808bf4a53643120d1c1e87c19280a4e"),
    ("fal/Qwen-Image-Edit-2511-Multiple-Angles-LoRA", "e3066224ab74263f4a5b6179cd1a3b0a15577e44",
     "qwen-image-edit-2511-multiple-angles-lora.safetensors", "loras",
     "42426ded4e25fd22879d9e198b857556445ef4ca56e8da3246d0345155bb6765"),
    ("Comfy-Org/Qwen-Image_ComfyUI", "46839d338df81ce625d5fae27d7e370314c0fbc9",
     "split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors", "text_encoders",
     "cb5636d852a0ea6a9075ab1bef496c0db7aef13c02350571e388aea959c5c0b4"),
    ("Comfy-Org/Qwen-Image_ComfyUI", "46839d338df81ce625d5fae27d7e370314c0fbc9",
     "split_files/vae/qwen_image_vae.safetensors", "vae",
     "a70580f0213e67967ee9c95f05bb400e8fb08307e017a924bf3441223e023d1f"),
]


def sha(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 24), b""):
            h.update(bloc)
    return h.hexdigest()


def main():
    t0 = time.time()
    azimuts = [int(a) for a in (sys.argv[1] if len(sys.argv) > 1 else "90,270").split(",")]
    entrees, sorties, temp = (Path(os.environ[k]) for k in ("AURORA_ENTREES", "AURORA_SORTIES", "AURORA_TEMP"))
    sorties.mkdir(parents=True, exist_ok=True)
    rapport = {"machine": os.environ.get("AURORA_DISTANT"), "etapes": {}}
    comfy = temp / "ComfyUI"
    if not comfy.exists():
        subprocess.run(["git", "clone", "-q", "https://github.com/comfyanonymous/ComfyUI", str(comfy)], check=True)
    subprocess.run(["git", "-C", str(comfy), "checkout", "-q", COMMIT_COMFY], check=True)
    import re
    exigences = [l for l in (comfy / "requirements.txt").read_text().splitlines()
                 if l.strip() and not l.startswith("#")
                 and re.split(r"[<>=~! ]", l.strip())[0] not in ("torch", "torchvision", "torchaudio")]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *exigences], check=True)
    rapport["etapes"]["comfy_s"] = round(time.time() - t0, 1)
    from huggingface_hub import hf_hub_download
    t = time.time()
    for depot, rev, chemin, dossier, attendu in POIDS:
        fichier = Path(hf_hub_download(depot, chemin, revision=rev, cache_dir=str(temp / "hf")))
        if sha(fichier) != attendu:
            raise RuntimeError("poids différents du poste : %s" % chemin)
        cible = comfy / "models" / dossier / Path(chemin).name
        cible.parent.mkdir(parents=True, exist_ok=True)
        if not cible.exists():
            cible.symlink_to(fichier)
    rapport["etapes"]["poids_s"] = round(time.time() - t, 1)
    rapport["poids_identiques_au_poste"] = True
    journal = open(temp / "comfy.log", "w")
    serveur = subprocess.Popen([sys.executable, "main.py", "--listen", "127.0.0.1", "--port", "8188"], cwd=comfy,
                               stdout=journal, stderr=subprocess.STDOUT)
    for _ in range(600):
        try:
            urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=5)
            break
        except Exception:
            if serveur.poll() is not None:
                raise RuntimeError("ComfyUI arrêté : " + (temp / "comfy.log").read_text()[-2000:])
            time.sleep(2)
    import torch
    rapport["carte"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    rapport["torch"] = torch.__version__
    # Détourage processeur, identique au poste (installé avant : le contrôle d'orientation s'en sert).
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "rembg==2.0.76", "onnxruntime==1.27.0"], check=True)
    import rembg, photo_rectifier
    from PIL import Image
    attendues = dict(l.split() for l in (ICI / "empreintes_modeles.txt").read_text().splitlines() if l.strip())
    for nom in attendues:
        rembg.new_session(nom.removesuffix(".onnx"))
    u2 = Path(os.environ.get("U2NET_HOME", Path.home() / ".u2net"))
    ecarts = [n for n, e in attendues.items() if sha(u2 / n) != e]
    rapport["modeles_detourage_identiques"] = not ecarts
    if ecarts:
        raise RuntimeError("modèles de détourage différents : %s" % ecarts)
    import vues_angles_qwen
    t = time.time()
    # Un sujet (entrees/face.png) ou un banc (entrees/sujets/<nom>/face.png). Vues déjà faites :
    # partenaire_<azimut>.png à côté de la face, partenaires du contrôle d'orientation.
    sujets = [entrees] if (entrees / "face.png").exists() else sorted(p.parent for p in entrees.glob("sujets/*/face.png"))
    rapport["sujets"] = {}
    for dossier_sujet in sujets:
        nom = "." if dossier_sujet == entrees else dossier_sujet.name
        sortie_sujet = sorties if nom == "." else sorties / nom
        partenaires = {int(c.stem.split("_")[1]): c for c in sorted(dossier_sujet.glob("partenaire_*.png"))}
        t = time.time()
        r = vues_angles_qwen.generer(dossier_sujet / "face.png", sortie_sujet, azimuts, detourage=False,
                                     partenaires=partenaires)
        r_sujet = {"partenaires": {a: str(c) for a, c in partenaires.items()}, "vues_s": round(time.time() - t, 1),
                   "vues": r}
        t = time.time()
        for v in r["vues"]:
            rgba, _ = photo_rectifier.detourer_sujet_intelligent(Image.open(v["brute"]).convert("RGB"),
                                                                 use_frontier_instance=False)
            rgba.convert("RGBA").save(sortie_sujet / ("vue_%03d.png" % v["azimut_deg"]))
        r_sujet["detourage_s"] = round(time.time() - t, 1)
        rapport["sujets"][nom] = r_sujet
        (sorties / "rapport.json").write_text(json.dumps(rapport, indent=1, ensure_ascii=False))
    if nom == ".":
        rapport["vues"] = rapport["sujets"]["."]["vues"]
    serveur.terminate()
    shutil.copy(temp / "comfy.log", sorties / "comfy.log")
    rapport["duree_s"] = round(time.time() - t0, 1)
    (sorties / "rapport.json").write_text(json.dumps(rapport, indent=1, ensure_ascii=False))
    print(json.dumps(rapport, ensure_ascii=False)[:3000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
