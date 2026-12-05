#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Vues d'autres angles d'un sujet, à partir de sa vue de face : Qwen-Image-Edit-2511 et la LoRA
« Multiple-Angles » de fal (96 poses : 8 azimuts × 4 élévations × 3 distances), dans ComfyUI.

Ces vues servent à `texture_reference_hd` pour peindre le dos et les côtés avec la même finesse que la face.
Les modèles sont ceux déjà présents dans `modele/comfyui/models` (vérifiés le 05/12/2026) :
`diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors`, `loras/qwen-image-edit-2511-multiple-angles-lora.
safetensors`, `text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors`, `vae/qwen_image_vae.safetensors`.

Graphe : celui publié avec la LoRA (`comfyui-workflow-multiple-angles.json`, fal, 2025), sans la LoRA
« Lightning » 4 pas (absente du PC) : 40 pas, CFG 4, comme le graphe de base de Qwen-Image-Edit-2511 dans la
documentation de ComfyUI. Force de la LoRA 0,9 (milieu de la plage 0,8–1,0 recommandée par ses auteurs).

Chaque vue est détourée (`volume_multivues.detourer`) et écrite en PNG RGBA. Avec `--sans-detourage`, seule la vue
brute est écrite : le détourage (BiRefNet, 13,5 Go de mémoire vive mesurés le 05/12/2026) se fait alors à part, une
fois Qwen-Image-Edit déchargé, car les deux ensemble dépassent les 30,5 Go du PC. Sa caméra n'est pas supposée :
`texture_reference_hd` la retrouve avec l'instrument de fidélité du juge, comme pour la vue de face.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import time
from pathlib import Path
from typing import Any

# Azimuts de la LoRA (0° = face, sens horaire vu de dessus) et leurs mots.
AZIMUTS = {0: "front view", 45: "front-right quarter view", 90: "right side view", 135: "back-right quarter view",
           180: "back view", 225: "back-left quarter view", 270: "left side view", 315: "front-left quarter view"}
ELEVATIONS = {-30: "low-angle shot", 0: "eye-level shot", 30: "elevated shot", 60: "high-angle shot"}
DISTANCES = {"close-up": "close-up", "medium": "medium shot", "wide": "wide shot"}

MODELES = {"unet": "qwen_image_edit_2511_fp8mixed.safetensors",
           "lora": "qwen-image-edit-2511-multiple-angles-lora.safetensors",
           "clip": "qwen_2.5_vl_7b_fp8_scaled.safetensors",
           "vae": "qwen_image_vae.safetensors"}
FORCE_LORA = 0.9
PAS, CFG = 40, 4.0


def invite(azimut: int, elevation: int = 0, distance: str = "medium") -> str:
    return "<sks> %s %s %s" % (AZIMUTS[azimut], ELEVATIONS[elevation], DISTANCES[distance])


def graphe(image_comfy: str, texte: str, graine: int) -> dict[str, Any]:
    """Graphe ComfyUI (format API) du flux publié avec la LoRA."""
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": MODELES["unet"], "weight_dtype": "default"}},
        "2": {"class_type": "LoraLoaderModelOnly",
              "inputs": {"model": ["1", 0], "lora_name": MODELES["lora"], "strength_model": FORCE_LORA}},
        "3": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["2", 0], "shift": 3.1}},
        "4": {"class_type": "CFGNorm", "inputs": {"model": ["3", 0], "strength": 1.0}},
        "5": {"class_type": "CLIPLoader", "inputs": {"clip_name": MODELES["clip"], "type": "qwen_image",
                                                       "device": "default"}},
        "6": {"class_type": "VAELoader", "inputs": {"vae_name": MODELES["vae"]}},
        "7": {"class_type": "LoadImage", "inputs": {"image": image_comfy}},
        "8": {"class_type": "FluxKontextImageScale", "inputs": {"image": ["7", 0]}},
        "9": {"class_type": "TextEncodeQwenImageEditPlus",
              "inputs": {"clip": ["5", 0], "vae": ["6", 0], "image1": ["8", 0], "prompt": texte}},
        "10": {"class_type": "TextEncodeQwenImageEditPlus",
               "inputs": {"clip": ["5", 0], "vae": ["6", 0], "image1": ["8", 0], "prompt": ""}},
        "11": {"class_type": "FluxKontextMultiReferenceLatentMethod",
               "inputs": {"conditioning": ["9", 0], "reference_latents_method": "index_timestep_zero"}},
        "12": {"class_type": "FluxKontextMultiReferenceLatentMethod",
               "inputs": {"conditioning": ["10", 0], "reference_latents_method": "index_timestep_zero"}},
        "13": {"class_type": "VAEEncode", "inputs": {"pixels": ["8", 0], "vae": ["6", 0]}},
        "14": {"class_type": "KSampler",
               "inputs": {"model": ["4", 0], "positive": ["11", 0], "negative": ["12", 0], "latent_image": ["13", 0],
                          "seed": int(graine), "steps": PAS, "cfg": CFG, "sampler_name": "euler",
                          "scheduler": "simple", "denoise": 1.0}},
        "15": {"class_type": "VAEDecode", "inputs": {"samples": ["14", 0], "vae": ["6", 0]}},
        "16": {"class_type": "SaveImage", "inputs": {"images": ["15", 0], "filename_prefix": "aurora_angle"}},
    }


def generer(face: str | Path, dossier: str | Path, azimuts: list[int], *, elevation: int = 0,
            distance: str = "medium", graine: int = 42, detourage: bool = True) -> dict[str, Any]:
    """Une vue par azimut, détourée (sauf `detourage=False`), dans `dossier`. Rend chemins, invites et pannes."""
    import comfy_client
    from PIL import Image

    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    rapport: dict[str, Any] = {"face": str(face), "vues": [], "pannes": []}
    sante = comfy_client.check_comfy_health()
    if not sante.get("online"):
        rapport["pannes"].append("ComfyUI indisponible : %s" % json.dumps(sante, ensure_ascii=False)[:300])
        return rapport
    nom_comfy = comfy_client.upload_reference_image(face)
    if not nom_comfy:
        rapport["pannes"].append("téléversement de la vue de face refusé par ComfyUI")
        return rapport
    for az in azimuts:
        texte = invite(az, elevation, distance)
        t = time.time()
        try:
            pid = comfy_client.submit_workflow(graphe(nom_comfy, texte, graine + az))
            octets = comfy_client.poll_job_completion(pid, timeout_s=1800.0)
        except (RuntimeError, OSError) as erreur:
            # OSError couvre TimeoutError : le 05/12/2026, ComfyUI a accepté le graphe mais répondu après les 30 s
            # de `submit_workflow` ; l'exception non rattrapée arrêtait le script et laissait le travail tourner seul.
            rapport["pannes"].append("azimut %d : %s: %s" % (az, type(erreur).__name__, str(erreur)[:400]))
            continue
        brute = Image.open(io.BytesIO(octets)).convert("RGB")
        brute_chemin = dossier / ("vue_%03d_brute.png" % az)
        brute.save(brute_chemin)
        chemin = brute_chemin
        if detourage:
            import volume_multivues

            rgba = volume_multivues.detourer(brute)
            chemin = dossier / ("vue_%03d.png" % az)
            rgba.save(chemin)
        rapport["vues"].append({"azimut_deg": az, "invite": texte, "chemin": str(chemin),
                                "brute": str(brute_chemin), "detouree": detourage, "taille": list(brute.size),
                                "duree_s": round(time.time() - t, 1)})
    (dossier / "vues.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1))
    return rapport


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="python -m vues_angles_qwen", description=__doc__.split("\n")[0])
    a.add_argument("face")
    a.add_argument("dossier")
    a.add_argument("--azimuts", default="90,180,270", help="liste d'azimuts parmi 0,45,…,315")
    a.add_argument("--elevation", type=int, default=0, choices=sorted(ELEVATIONS))
    a.add_argument("--distance", default="medium", choices=sorted(DISTANCES))
    a.add_argument("--graine", type=int, default=42)
    a.add_argument("--sans-detourage", action="store_true",
                   help="écrit seulement la vue brute ; détourer ensuite à part, Qwen-Image-Edit déchargé")
    o = a.parse_args(sys.argv[1:] if arguments is None else arguments)
    azimuts = [int(x) for x in o.azimuts.split(",") if x.strip()]
    inconnus = [x for x in azimuts if x not in AZIMUTS]
    if inconnus:
        print(json.dumps({"erreur": "azimuts hors de la LoRA : %s" % inconnus}))
        return 2
    r = generer(o.face, o.dossier, azimuts, elevation=o.elevation, distance=o.distance, graine=o.graine,
                detourage=not o.sans_detourage)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["vues"] and not r["pannes"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
