#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Super-résolution SeedVR2 d'une vue de référence (RGBA), sur le poste, pour la texture haute définition.

Pourquoi : la référence d'un sujet est vue à ~1024 px ; projetée sur un atlas 8K, chaque pixel couvre plusieurs
texels. SeedVR2 7B (numz/SeedVR2_comfyUI, Apache 2.0) l'agrandit à 2048 ; le juge de fidélité, mesuré contre la
référence D'ORIGINE, a monté de 0,648 à 0,655 sur le personnage du banc 20261128_nuit (06/12/2026, Colab A100). Le
résultat n'est jamais livré sans ce juge : `texture_reference_hd.affiner_meilleur` garde la meilleure projection.

Le modèle complet (7B, fp16 : aucune quantification) tient sur la carte de 16 Go par échange de blocs avec la mémoire
vive (`--blocks_to_swap`). Les poids ne sont JAMAIS téléchargés ici : le CLI le ferait seul s'ils manquaient, sur un
disque parfois plein. Absents ou incomplets (taille différente du registre), l'étape répond « non disponible » avec
le motif, et le pipeline continue sans elle.

    python -m super_resolution_vues vue.png sortie.png [--cote 2048]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ICI = Path(__file__).resolve().parent
RACINE = ICI.parents[1]
COMFY = Path(os.environ.get("AURORA_COMFYUI", RACINE / "modele" / "comfyui"))
NOEUD = COMFY / "custom_nodes" / "ComfyUI-SeedVR2_VideoUpscaler"
POIDS = Path(os.environ.get("AURORA_SEEDVR2_POIDS", COMFY / "models" / "SEEDVR2"))
PYTHON = Path(os.environ.get("AURORA_COMFYUI_PYTHON", COMFY / "venv" / "bin" / "python"))
MODELE = "seedvr2_ema_7b_fp16.safetensors"
VAE = "ema_vae_fp16.safetensors"
# Tailles exactes du dépôt numz/SeedVR2_comfyUI, révision 09ced710 (SHA-256 contrôlés par le job distant seedvr2) :
# un fichier tronqué par un disque plein a une autre taille.
TAILLES = {MODELE: 16_479_334_424, VAE: 501_324_814}
# 7B : 36 blocs au plus. Tous échangés : pic carte mesuré 19,5 Go sans échange sur A100, la carte du poste a 16 Go.
BLOCS_ECHANGES = 36
COTE = 2048


def disponible() -> tuple[bool, str]:
    if not (NOEUD / "inference_cli.py").is_file():
        return False, "nœud ComfyUI-SeedVR2 absent (%s)" % NOEUD
    if not PYTHON.is_file():
        return False, "python de ComfyUI absent (%s)" % PYTHON
    for nom, taille in TAILLES.items():
        f = POIDS / nom
        if not f.is_file():
            return False, "poids absent : %s (%.1f Go à placer dans %s)" % (nom, taille / 1e9, POIDS)
        if f.stat().st_size != taille:
            return False, "poids incomplet : %s (%d octets au lieu de %d)" % (nom, f.stat().st_size, taille)
    return True, "SeedVR2 7B fp16 présent"


def agrandir(vue: str | Path, sortie: str | Path, cote: int = COTE) -> dict[str, Any]:
    """Agrandit la vue RGBA `vue` (côté court visé `cote`) : couleur par SeedVR2 sur fond blanc, alpha par Lanczos.
    Rend {"ok", "sortie", "motif", "s", "taille"} ; n'écrit `sortie` qu'en cas de réussite."""
    import numpy as np
    from PIL import Image

    ok, motif = disponible()
    r: dict[str, Any] = {"ok": False, "motif": motif}
    if not ok:
        return r
    t0 = time.time()
    Image.MAX_IMAGE_PIXELS = None
    im = np.asarray(Image.open(vue).convert("RGBA")).astype(np.float64)
    a = im[..., 3:4] / 255.0
    with tempfile.TemporaryDirectory(prefix="seedvr2_") as tmp:
        tmp = Path(tmp)
        blanc, brute = tmp / "vue.png", tmp / "agrandie.png"
        Image.fromarray(np.clip(np.rint(im[..., :3] * a + 255.0 * (1 - a)), 0, 255).astype(np.uint8)).save(blanc)
        cmd = [str(PYTHON), "inference_cli.py", str(blanc), "--output", str(brute), "--output_format", "png",
               "--model_dir", str(POIDS), "--dit_model", MODELE, "--resolution", str(int(cote)),
               "--batch_size", "1", "--seed", "42", "--color_correction", "lab",
               "--dit_offload_device", "cpu", "--blocks_to_swap", str(BLOCS_ECHANGES), "--swap_io_components",
               "--vae_offload_device", "cpu", "--tensor_offload_device", "cpu",
               "--vae_encode_tiled", "--vae_decode_tiled"]
        p = subprocess.run(cmd, cwd=NOEUD, capture_output=True, text=True)
        if not brute.is_file():  # le CLI peut nommer lui-même sa sortie à côté de --output
            autres = sorted((x for x in tmp.rglob("*.png") if x != blanc), key=lambda x: x.stat().st_mtime)
            if autres:
                brute = autres[-1]
        if p.returncode or not brute.is_file():
            r.update(motif="SeedVR2 en panne (code %d) : %s" % (p.returncode, (p.stderr or p.stdout)[-600:]),
                     s=round(time.time() - t0, 1))
            return r
        rgb = Image.open(brute).convert("RGB")
        alpha = Image.fromarray(im[..., 3].astype(np.uint8)).resize(rgb.size, Image.LANCZOS)
        Path(sortie).parent.mkdir(parents=True, exist_ok=True)
        Image.merge("RGBA", (*rgb.split(), alpha)).save(sortie)
    r.update(ok=True, sortie=str(sortie), motif="agrandie", taille=list(rgb.size), s=round(time.time() - t0, 1))
    return r


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="python -m super_resolution_vues", description=__doc__.split("\n")[0])
    a.add_argument("vue")
    a.add_argument("sortie")
    a.add_argument("--cote", type=int, default=COTE)
    o = a.parse_args(sys.argv[1:] if arguments is None else arguments)
    r = agrandir(o.vue, o.sortie, o.cote)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
