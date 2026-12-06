#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Normales de surface estimées depuis une image, par deux estimateurs indépendants, dans UN repère commun.

Repère de sortie (celui de Marigold, documentation diffusers) : X vers la droite de l'image, Y vers le haut, Z vers
l'observateur ; une surface vue de face a la normale (0, 0, 1).

- `marigold` : Marigold-normals v1.1 (prs-eth, diffusion, Apache 2.0), dans l'environnement de l'application
  (diffusers), ensemble de `ENSEMBLE` tirages pour la précision.
- `moge` : MoGe-2 ViT-L à tête de normales (Microsoft, MIT), par l'implantation native de ComfyUI
  (`comfy.ldm.moge`), poids `models/geometry_estimation/moge_2_vitl_normal_fp16.safetensors`. Sa convention est
  celle d'OpenCV (X droite, Y bas, Z vers la scène, normale tournée vers la caméra) : convertie en (x, −y, −z).

Deux familles différentes (diffusion sur Stable Diffusion contre transformeur DINOv2 entraîné sur la géométrie) :
l'une sert à CUIRE le relief, l'autre à le JUGER, pour que le juge ne soit pas l'estimateur qui a fabriqué le
relief. Chacune tourne dans son propre processus : la mémoire de la carte est rendue à sa sortie.

Aucun poids n'est téléchargé ici : absent du cache local, l'estimateur répond « non disponible ».

    python -m normales_estimees METHODE image.png sortie.npz
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

ICI = Path(__file__).resolve().parent
RACINE = ICI.parents[1]
COMFY = Path(os.environ.get("AURORA_COMFYUI", RACINE / "modele" / "comfyui"))
PYTHON_COMFY = Path(os.environ.get("AURORA_COMFYUI_PYTHON", COMFY / "venv" / "bin" / "python"))
POIDS_MOGE = COMFY / "models" / "geometry_estimation" / "moge_2_vitl_normal_fp16.safetensors"
DEPOT_MARIGOLD = "prs-eth/marigold-normals-v1-1"
# Tirages moyennés par Marigold (son mécanisme d'ensemble, actif dès 3) : la documentation le recommande pour la
# précision des normales ; 10 est la valeur de son article pour les mesures.
ENSEMBLE = 10
METHODES = ("marigold", "moge")


def _marigold_local() -> bool:
    from huggingface_hub import try_to_load_from_cache

    return isinstance(try_to_load_from_cache(DEPOT_MARIGOLD, "model_index.json"), str)


def disponible(methode: str) -> tuple[bool, str]:
    if methode == "marigold":
        try:
            return (True, "Marigold-normals v1.1 en cache") if _marigold_local() else (
                False, "poids %s absents du cache local" % DEPOT_MARIGOLD)
        except Exception as erreur:  # noqa: BLE001 - l'absence de huggingface_hub vaut « non disponible »
            return False, repr(erreur)
    if methode == "moge":
        if not POIDS_MOGE.is_file():
            return False, "poids MoGe-2 absents (%s)" % POIDS_MOGE
        if not PYTHON_COMFY.is_file():
            return False, "python de ComfyUI absent (%s)" % PYTHON_COMFY
        return True, "MoGe-2 ViT-L (ComfyUI natif)"
    return False, "méthode inconnue : %s" % methode


def estimer(image: Any, methode: str) -> dict[str, Any]:
    """Normales estimées de l'image RGBA (chemin ou tableau uint8 H×W×4 ; l'alpha masque le fond, posé en blanc).
    Rend {"ok", "normales" (H, W, 3) float32 unitaires dans le repère commun, "valide" (H, W) bool, "motif"}."""
    from PIL import Image

    ok, motif = disponible(methode)
    if not ok:
        return {"ok": False, "motif": motif}
    rgba = np.asarray(Image.open(image).convert("RGBA")) if not isinstance(image, np.ndarray) else image
    if rgba.shape[2] == 3:
        rgba = np.concatenate([rgba, np.full(rgba.shape[:2] + (1,), 255, np.uint8)], axis=2)
    a = rgba[..., 3:4].astype(np.float64) / 255.0
    rgb = np.clip(np.rint(rgba[..., :3] * a + 255.0 * (1 - a)), 0, 255).astype(np.uint8)
    with tempfile.TemporaryDirectory(prefix="normales_") as tmp:
        entree, sortie = Path(tmp) / "image.png", Path(tmp) / "normales.npz"
        Image.fromarray(rgb).save(entree)
        python = sys.executable if methode == "marigold" else str(PYTHON_COMFY)
        p = subprocess.run([python, str(Path(__file__).resolve()), methode, str(entree), str(sortie)],
                           capture_output=True, text=True, cwd=str(COMFY if methode == "moge" else ICI),
                           env=dict(os.environ, AURORA_NORMALES_TRAVAIL="1"))
        if p.returncode or not sortie.is_file():
            return {"ok": False, "motif": "%s en panne (code %d) : %s" % (methode, p.returncode,
                                                                      (p.stderr or p.stdout)[-800:])}
        lu = np.load(sortie)
        n, valide = lu["normales"].astype(np.float32), lu["valide"].astype(bool)
    valide &= rgba[..., 3] > 127
    return {"ok": True, "normales": n, "valide": valide, "motif": motif, "methode": methode}


# ------------------------------------------------------------------------------- travail en sous-processus

def _travail_marigold(entree: Path) -> tuple[np.ndarray, np.ndarray]:
    import torch
    from diffusers import MarigoldNormalsPipeline
    from PIL import Image

    carte = torch.cuda.is_available()
    pipe = MarigoldNormalsPipeline.from_pretrained(DEPOT_MARIGOLD, local_files_only=True,
                                                   torch_dtype=torch.float16 if carte else torch.float32)
    pipe = pipe.to("cuda" if carte else "cpu")
    image = Image.open(entree).convert("RGB")
    sortie = pipe(image, ensemble_size=ENSEMBLE, generator=torch.Generator(device="cpu").manual_seed(0),
                  output_type="np")
    n = np.asarray(sortie.prediction, dtype=np.float32).reshape(image.size[1], image.size[0], 3)
    n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-12)
    return n, np.ones(n.shape[:2], bool)


def _travail_moge(entree: Path) -> tuple[np.ndarray, np.ndarray]:
    sys.argv = sys.argv[:1]  # comfy.cli_args lit sys.argv à l'import
    sys.path.insert(0, str(COMFY))
    import comfy.utils
    import torch
    from comfy.ldm.moge.model import MoGeModel
    from PIL import Image

    modele = MoGeModel(comfy.utils.load_torch_file(str(POIDS_MOGE), safe_load=True))
    rgb = np.asarray(Image.open(entree).convert("RGB")).astype(np.float32) / 255.0
    image = torch.from_numpy(rgb).permute(2, 0, 1)[None]
    with torch.no_grad():
        r = modele.infer(image, resolution_level=9, apply_mask=True)
    if "normal" not in r:
        raise RuntimeError("le modèle MoGe chargé n'a pas de tête de normales")
    n = r["normal"][0].float().cpu().numpy()
    n = np.stack([n[..., 0], -n[..., 1], -n[..., 2]], axis=-1)  # OpenCV → X droite, Y haut, Z observateur
    n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-12)
    valide = r["mask"][0].cpu().numpy().astype(bool) & (np.linalg.norm(n, axis=2) > 0.5)
    return n.astype(np.float32), valide


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    if len(arguments) != 3 or arguments[0] not in METHODES:
        print("usage : normales_estimees {%s} image.png sortie.npz" % "|".join(METHODES), file=sys.stderr)
        return 2
    methode, entree, sortie = arguments[0], Path(arguments[1]), Path(arguments[2])
    if os.environ.get("AURORA_NORMALES_TRAVAIL") != "1":
        r = estimer(entree, methode)
        if not r["ok"]:
            print(json.dumps({"ok": False, "motif": r["motif"]}, ensure_ascii=False))
            return 1
        np.savez_compressed(sortie, normales=r["normales"], valide=r["valide"])
        print(json.dumps({"ok": True, "forme": list(r["normales"].shape)}))
        return 0
    n, valide = (_travail_marigold if methode == "marigold" else _travail_moge)(entree)
    np.savez_compressed(sortie, normales=n, valide=valide)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
