"""Super-résolution SeedVR2 des vues de référence, à distance sur une grande carte.

Code : ComfyUI-SeedVR2_VideoUpscaler (numz, Apache 2.0) au commit COMMIT_CODE, interface en ligne de commande
`inference_cli.py`. Poids : dépôt public numz/SeedVR2_comfyUI (Apache 2.0) à la révision REVISION_POIDS, SHA-256
vérifiés (ce sont ceux du registre du code). Aucun jeton.

Argument : configurations séparées par des virgules, chacune `modele:resolution` (côté court visé, en pixels).
Entrées : entrees/*.png (RGBA, alpha = détourage). La couleur est agrandie par SeedVR2 sur fond blanc (le fond des
vues générées) ; l'alpha, simple masque, est agrandi par Lanczos puis recoupé à [0, 255].
Sorties : <config>/<vue>.png (RGBA, même cadre agrandi), rapport.json (durées, pic mémoire carte, tailles).
"""
import hashlib, json, os, shutil, subprocess, sys, threading, time
from pathlib import Path

COMMIT_CODE = "f7362118d67db1045f4374428a0f5c814c7d0b7a"
DEPOT_POIDS, REVISION_POIDS = "numz/SeedVR2_comfyUI", "09ced71023636e9bc8cdf9cdecfb2625d1e691e8"
SHA = {
    "seedvr2_ema_7b_fp16.safetensors": "7b8241aa957606ab6cfb66edabc96d43234f9819c5392b44d2492d9f0b0bbe4a",
    "seedvr2_ema_7b_sharp_fp16.safetensors": "20a93e01ff24beaeebc5de4e4e5be924359606c356c9c51509fba245bd2d77dd",
    "seedvr2_ema_3b_fp16.safetensors": "2fd0e03a3dad24e07086750360727ca437de4ecd456f769856e960ae93e2b304",
    "ema_vae_fp16.safetensors": "20678548f420d98d26f11442d3528f8b8c94e57ee046ef93dbb7633da8612ca1",
}


def sha(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 24), b""):
            h.update(bloc)
    return h.hexdigest()


class Pic:
    """Pic de mémoire carte relevé par nvidia-smi toutes les secondes."""
    def __init__(self):
        self.mo, self._stop = 0, False
        threading.Thread(target=self._boucle, daemon=True).start()

    def _boucle(self):
        while not self._stop:
            try:
                s = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                   capture_output=True, text=True, timeout=10).stdout
                self.mo = max([self.mo] + [int(x) for x in s.split()])
            except Exception:
                pass
            time.sleep(1)


def main():
    t0 = time.time()
    configs = [(c.split(":")[0], int(c.split(":")[1])) for c in (sys.argv[1] if len(sys.argv) > 1 else
               "seedvr2_ema_7b_fp16:2048").split(",")]
    entrees, sorties, temp = (Path(os.environ[k]) for k in ("AURORA_ENTREES", "AURORA_SORTIES", "AURORA_TEMP"))
    sorties.mkdir(parents=True, exist_ok=True)
    rapport = {"machine": os.environ.get("AURORA_DISTANT"), "commit_code": COMMIT_CODE,
               "poids": {"depot": DEPOT_POIDS, "revision": REVISION_POIDS}, "etapes": {}, "configs": []}
    code = temp / "seedvr2"
    if not code.exists():
        subprocess.run(["git", "clone", "-q", "https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler", str(code)],
                       check=True)
    subprocess.run(["git", "-C", str(code), "checkout", "-q", COMMIT_CODE], check=True)
    exigences = [l.strip() for l in (code / "requirements.txt").read_text().splitlines()
                 if l.strip() and not l.startswith("#") and l.split(">")[0].split("=")[0].strip()
                 not in ("torch", "torchvision", "numpy")]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *exigences], check=True)
    rapport["etapes"]["code_s"] = round(time.time() - t0, 1)

    from huggingface_hub import hf_hub_download
    t = time.time()
    modeles = temp / "modeles"
    modeles.mkdir(exist_ok=True)
    for nom in sorted({m + ".safetensors" for m, _ in configs} | {"ema_vae_fp16.safetensors"}):
        f = Path(hf_hub_download(DEPOT_POIDS, nom, revision=REVISION_POIDS, cache_dir=str(temp / "hf")))
        if sha(f) != SHA[nom]:
            raise RuntimeError("SHA-256 inattendu : %s" % nom)
        cible = modeles / nom
        if not cible.exists():
            cible.symlink_to(f)
    rapport["etapes"]["poids_s"] = round(time.time() - t, 1)

    import numpy as np
    from PIL import Image
    vues = sorted(entrees.glob("*.png"))
    blanc = temp / "rgb"
    blanc.mkdir(exist_ok=True)
    alphas = {}
    for v in vues:
        im = np.asarray(Image.open(v).convert("RGBA")).astype(np.float64)
        a = im[..., 3:4] / 255.0
        Image.fromarray(np.clip(np.rint(im[..., :3] * a + 255.0 * (1 - a)), 0, 255).astype(np.uint8)).save(
            blanc / v.name)
        alphas[v.stem] = Image.fromarray(im[..., 3].astype(np.uint8))
    pic = Pic()
    for modele, res in configs:
        etiquette = "%s_%d" % (modele.replace("seedvr2_ema_", ""), res)
        dossier = sorties / etiquette
        dossier.mkdir(exist_ok=True)
        r = {"modele": modele, "resolution": res, "vues": {}}
        for v in vues:
            pic.mo = 0
            t = time.time()
            brute = temp / ("%s_%s.png" % (etiquette, v.stem))
            cmd = [sys.executable, "inference_cli.py", str(blanc / v.name), "--output", str(brute),
                   "--model_dir", str(modeles), "--dit_model", modele + ".safetensors", "--resolution", str(res),
                   "--batch_size", "1", "--seed", "42", "--color_correction", "lab",
                   "--vae_encode_tiled", "--vae_decode_tiled"]
            p = subprocess.run(cmd, cwd=code, capture_output=True, text=True)
            (dossier / (v.stem + ".log")).write_text(p.stdout[-20000:] + "\n--- stderr ---\n" + p.stderr[-20000:])
            if not brute.exists():  # l'interface peut nommer elle-même la sortie à côté de --output
                autres = sorted(temp.rglob("*%s*.png" % v.stem), key=lambda x: x.stat().st_mtime)
                autres = [x for x in autres if x.parent != blanc and x.stat().st_mtime >= t]
                if autres:
                    shutil.move(str(autres[-1]), str(brute))
            if p.returncode or not brute.exists():
                r["vues"][v.stem] = {"panne": "code %d" % p.returncode, "s": round(time.time() - t, 1)}
                continue
            rgb = Image.open(brute).convert("RGB")
            alpha = alphas[v.stem].resize(rgb.size, Image.LANCZOS)
            sortie = Image.merge("RGBA", (*rgb.split(), alpha))
            sortie.save(dossier / (v.stem + ".png"))
            r["vues"][v.stem] = {"taille": list(rgb.size), "s": round(time.time() - t, 1), "pic_carte_mo": pic.mo}
        rapport["configs"].append(r)
        (sorties / "rapport.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1))
    pic._stop = True
    rapport["duree_s"] = round(time.time() - t0, 1)
    (sorties / "rapport.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1))
    ok = any("taille" in x for c in rapport["configs"] for x in c["vues"].values())
    print(json.dumps({"ok": ok, "duree_s": rapport["duree_s"]}))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
