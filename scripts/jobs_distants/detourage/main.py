"""Détourage à distance, identique au poste : `volume_multivues.detourer` (photo_rectifier, chaîne rembg sur
processeur : birefnet-general, isnet-general-use, u2net), mêmes fichiers ONNX vérifiés par SHA-256.

Entrées : toutes les images de AURORA_ENTREES. Sorties : <nom>_detouree.png (RGBA) dans AURORA_SORTIES, et
rapport.json. `photo_rectifier.py` est copié depuis application/python-services au moment de l'envoi (pas de
copie suivie par git, pour qu'il ne diverge jamais).
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))


def _sha(chemin: Path) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 24), b""):
            h.update(bloc)
    return h.hexdigest()


def main() -> int:
    from PIL import Image
    import rembg
    import photo_rectifier

    entrees, sorties = Path(os.environ["AURORA_ENTREES"]), Path(os.environ["AURORA_SORTIES"])
    sorties.mkdir(parents=True, exist_ok=True)
    attendues = dict(l.split() for l in (ICI / "empreintes_modeles.txt").read_text().splitlines() if l.strip())
    dossier_modeles = Path(os.environ.get("U2NET_HOME", Path.home() / ".u2net"))
    for nom in attendues:
        rembg.new_session(nom.removesuffix(".onnx"))  # télécharge le fichier s'il manque
    empreintes = {nom: _sha(dossier_modeles / nom) for nom in attendues}
    ecarts = {n: (empreintes[n], attendues[n]) for n in attendues if empreintes[n] != attendues[n]}
    rapport = {"machine": os.environ.get("AURORA_DISTANT"), "modeles_identiques_au_poste": not ecarts,
               "ecarts": ecarts, "images": []}
    if ecarts:
        (sorties / "rapport.json").write_text(json.dumps(rapport, indent=1))
        print("modèles différents du poste :", ecarts)
        return 3
    for chemin in sorted(p for p in entrees.rglob("*") if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")):
        t = time.time()
        image = Image.open(chemin)
        if image.mode == "RGBA" and image.getextrema()[3][0] < 250:
            rgba = image
        else:
            rgba, _ = photo_rectifier.detourer_sujet_intelligent(image.convert("RGB"), use_frontier_instance=False)
        sortie = sorties / (chemin.stem.removesuffix("_brute") + ".png")
        rgba.convert("RGBA").save(sortie)
        rapport["images"].append({"entree": chemin.name, "sortie": sortie.name, "duree_s": round(time.time() - t, 1)})
        print(rapport["images"][-1], flush=True)
    (sorties / "rapport.json").write_text(json.dumps(rapport, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
