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


# --- Contrôle d'orientation -------------------------------------------------------------------------------
# La LoRA ne suit pas toujours le côté demandé : le 06/12/2026, « left side view » (270°) a rendu un trois-quarts
# tourné du même côté que la vue à 90°. Le miroir du sujet par son plan de symétrie envoie l'azimut a sur 360 − a :
# la silhouette d'une vue doit donc ressembler à celle de sa vue partenaire RETOURNÉE plus qu'à la vue partenaire
# telle quelle. Mesure : g = (IoU(vue, miroir(partenaire)) − IoU(vue, partenaire)) / asymétrie(partenaire), où
# l'asymétrie vaut 1 − IoU(partenaire, miroir(partenaire)). g = +1 pour un miroir parfait, −1 pour une copie du
# même côté. Verdict par tiers de cet intervalle (définition) ; sous ASYMETRIE_MIN, la silhouette partenaire ne
# porte pas de sens et le contrôle est indéterminé.
COTE_SILHOUETTE = 256          # hauteur de la silhouette normalisée, en pixels
SEUIL_VERDICT = 1.0 / 3.0      # tiers de l'intervalle [−1, 1] de g (définition)
# Bruit de la mesure : le miroir exact d'une vue détourée donne g = 0,89 au lieu de 1 (perte d'IoU 0,028 au cadrage,
# mesurée le 06/12/2026 sur vue_090.png) ; une asymétrie sous 3 × 0,03 ne se distingue plus de ce bruit.
ASYMETRIE_MIN = 0.09
ESSAIS_ORIENTATION = 3         # nouvelles graines avant le passage par un azimut voisin


def partenaire_miroir(azimut: int) -> int | None:
    """Azimut vu dans le miroir du plan de symétrie du sujet ; None pour la face et le dos (leur propre miroir)."""
    a = (360 - azimut) % 360
    return None if a == azimut else a


def _masque_otsu(rgb: Any) -> Any:
    import numpy as np

    rgb = rgb.astype(float)
    bord = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    d = np.linalg.norm(rgb - np.median(bord, axis=0), axis=2)
    h, _ = np.histogram(d, 256, (0.0, float(d.max()) + 1e-6))
    p = h / max(1, h.sum())
    w, mu = np.cumsum(p), np.cumsum(p * np.arange(256))
    inter = (mu[-1] * w - mu) ** 2 / (w * (1.0 - w) + 1e-12)
    return d > (int(np.argmax(inter)) + 0.5) * (float(d.max()) + 1e-6) / 256


def _ecart_azimut(a: int, b: int) -> int:
    d = abs(a - b) % 360
    return min(d, 360 - d)


def masque_sujet(image: Any, detoureur: Any = None) -> tuple[Any, str]:
    """Masque du sujet : alpha s'il porte un détourage, sinon `detoureur(image) -> RGBA`, sinon Otsu sur la distance
    au fond (approximatif : il perd une fourrure blanche sur fond clair, vu le 06/12/2026)."""
    import numpy as np
    from scipy import ndimage

    rgba = np.asarray(image.convert("RGBA"))
    alpha = rgba[..., 3]
    if alpha.min() < 128 <= alpha.max():
        m, source = alpha > 127, "alpha"
    elif detoureur is not None:
        m, source = np.asarray(detoureur(image.convert("RGB")).convert("RGBA"))[..., 3] > 127, "detoureur"
    else:
        m, source = _masque_otsu(rgba[..., :3]), "otsu"
    etiquettes, n = ndimage.label(m)
    if n > 1:
        m = etiquettes == 1 + int(np.argmax(ndimage.sum(m, etiquettes, range(1, n + 1))))
    return ndimage.binary_fill_holes(m), source


def silhouette_normalisee(masque: Any) -> Any:
    """Silhouette ramenée à COTE_SILHOUETTE de haut, centrée sur le centre de sa boîte (cadrage et échelle ôtés)."""
    import numpy as np
    from PIL import Image

    lignes, colonnes = np.nonzero(masque)
    if not len(lignes):
        return np.zeros((COTE_SILHOUETTE, 2 * COTE_SILHOUETTE), bool)
    y0, y1, x0, x1 = lignes.min(), lignes.max() + 1, colonnes.min(), colonnes.max() + 1
    echelle = COTE_SILHOUETTE / (y1 - y0)
    largeur = min(2 * COTE_SILHOUETTE, max(1, round((x1 - x0) * echelle)))
    reduit = np.asarray(Image.fromarray(masque[y0:y1, x0:x1].astype(np.uint8) * 255)
                        .resize((largeur, COTE_SILHOUETTE), Image.BILINEAR)) > 127
    toile = np.zeros((COTE_SILHOUETTE, 2 * COTE_SILHOUETTE), bool)
    gauche = COTE_SILHOUETTE - largeur // 2
    toile[:, gauche:gauche + largeur] = reduit
    return toile


def _iou(a: Any, b: Any) -> float:
    return float((a & b).sum()) / max(1, int((a | b).sum()))


def controle_orientation(vue: Any, partenaire: Any, detoureur: Any = None) -> dict[str, Any]:
    """Compare la vue à sa vue partenaire miroir (voir l'en-tête de section). Rend le verdict et les mesures."""
    mv, sv = masque_sujet(vue, detoureur)
    mp, sp = masque_sujet(partenaire, detoureur)
    v, p = silhouette_normalisee(mv), silhouette_normalisee(mp)
    pm = p[:, ::-1]
    iou_miroir, iou_meme, asymetrie = _iou(v, pm), _iou(v, p), 1.0 - _iou(p, pm)
    r: dict[str, Any] = {"iou_miroir": round(iou_miroir, 4), "iou_meme_cote": round(iou_meme, 4),
                         "asymetrie_partenaire": round(asymetrie, 4), "masques": [sv, sp]}
    if asymetrie < ASYMETRIE_MIN:
        r.update(verdict="indetermine", g=None, raison="silhouette partenaire presque symétrique")
        return r
    g = (iou_miroir - iou_meme) / asymetrie
    r["g"] = round(g, 4)
    r["verdict"] = "oriente" if g > SEUIL_VERDICT else ("inverse" if g < -SEUIL_VERDICT else "indetermine")
    return r


def detoureur_par_defaut() -> Any:
    """Détourage processeur léger (rembg, `photo_rectifier`) pour le contrôle ; None s'il est absent."""
    try:
        import photo_rectifier
    except Exception:  # noqa: BLE001 - le contrôle retombe alors sur Otsu, signalé dans le rapport
        return None

    def detourer(image: Any) -> Any:
        return photo_rectifier.detourer_sujet_intelligent(image, use_frontier_instance=False)[0]

    return detourer


def generer(face: str | Path, dossier: str | Path, azimuts: list[int], *, elevation: int = 0,
            distance: str = "medium", graine: int = 42, detourage: bool = True,
            partenaires: dict[int, str | Path] | None = None, controle: bool = True,
            essais_orientation: int = ESSAIS_ORIENTATION, detoureur: Any = "defaut") -> dict[str, Any]:
    """Une vue par azimut, détourée (sauf `detourage=False`), dans `dossier`. Rend chemins, invites et pannes.

    Chaque vue latérale est contrôlée contre sa vue partenaire miroir (`partenaires` {azimut: chemin} pour des vues
    déjà faites, sinon celles de ce même appel) : si elle est tournée du mauvais côté, elle est refaite avec
    `essais_orientation` nouvelles graines, puis en partant d'une vue voisine (azimut ± 45°) au lieu de la face.
    """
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
    if detoureur == "defaut":
        detoureur = None if detourage else detoureur_par_defaut()
    deja: dict[int, Any] = {int(a): Image.open(c) for a, c in (partenaires or {}).items()}

    def rendre(az: int, entree: str, graine_vue: int, suffixe: str = "") -> tuple[Any, Any, Path, Path]:
        texte = invite(az, elevation, distance)
        pid = comfy_client.submit_workflow(graphe(entree, texte, graine_vue))
        octets = comfy_client.poll_job_completion(pid, timeout_s=1800.0)
        brute = Image.open(io.BytesIO(octets)).convert("RGB")
        brute_chemin = dossier / ("vue_%03d%s_brute.png" % (az, suffixe))
        brute.save(brute_chemin)
        image, chemin = brute, brute_chemin
        if detourage:
            import volume_multivues

            image = volume_multivues.detourer(brute)
            chemin = dossier / ("vue_%03d%s.png" % (az, suffixe))
            image.save(chemin)
        return brute, image, brute_chemin, chemin

    for az in azimuts:
        texte = invite(az, elevation, distance)
        t = time.time()
        essais: list[dict[str, Any]] = []
        try:
            brute, image, brute_chemin, chemin = rendre(az, nom_comfy, graine + az)
            partenaire = partenaire_miroir(az)
            if controle and partenaire is not None and partenaire in deja:
                verdict = controle_orientation(image, deja[partenaire], detoureur)
                essais.append(dict(verdict, graine=graine + az, depart="face"))
                # Nouvelles graines ; puis départ d'une vue déjà faite à 90° au plus (la LoRA lit la pose de l'image
                # d'entrée : le 06/12/2026, quatre graines depuis la face ont toutes rendu 270° du côté de 90°) ;
                # puis d'une vue voisine générée (azimut ± 45°).
                plans: list[Any] = [(nom_comfy, graine + az + 1000 * k, "face", "_essai%d" % k)
                                    for k in range(1, essais_orientation + 1)]
                connues = sorted((a for a in deja if a not in (az, partenaire) and _ecart_azimut(a, az) <= 90),
                                 key=lambda a: _ecart_azimut(a, az))
                plans += [("connue", a) for a in connues]
                plans += [("voisine", v % 360) for v in (az + 45, az - 45)
                          if v % 360 not in (0, 180, partenaire) and v % 360 not in connues]
                if verdict["verdict"] != "inverse":
                    plans = []
                meilleur = (verdict.get("g") if verdict.get("g") is not None else -1.0, brute, image, brute_chemin,
                            chemin)
                for plan in plans:
                    if verdict["verdict"] == "oriente":
                        break
                    if plan[0] in ("connue", "voisine"):
                        depart_az = plan[1]
                        if plan[0] == "voisine":
                            _, _, _, chemin_d = rendre(depart_az, nom_comfy, graine + depart_az, "_voisine")
                        else:
                            chemin_d = dossier / ("depart_%03d.png" % depart_az)
                            deja[depart_az].convert("RGB").save(chemin_d)
                        nom_d = comfy_client.upload_reference_image(chemin_d)
                        if not nom_d:
                            continue
                        plan = (nom_d, graine + az, "vue %d" % depart_az, "_depuis%03d" % depart_az)
                    entree, g_vue, depart, suffixe = plan
                    b2, i2, bc2, c2 = rendre(az, entree, g_vue, suffixe)
                    verdict = controle_orientation(i2, deja[partenaire], detoureur)
                    essais.append(dict(verdict, graine=g_vue, depart=depart))
                    g2 = verdict.get("g") if verdict.get("g") is not None else -1.0
                    if verdict["verdict"] == "oriente" or g2 > meilleur[0]:
                        meilleur = (g2, b2, i2, bc2, c2)
                _, brute, image, brute_chemin, chemin = meilleur
                # Une vue déjà vue tournée du mauvais côté n'est acceptée que franchement orientée : un « indéterminé »
                # après une inversion était un trois-quarts encore tourné du côté de la vue partenaire (06/12/2026).
                if len(essais) > 1 and verdict["verdict"] != "oriente":
                    rapport["pannes"].append("azimut %d : jamais franchement orientée à l'opposé de la vue %d en %d "
                                             "essais (meilleur g = %.2f)" % (az, partenaire, len(essais), meilleur[0]))
        except (RuntimeError, OSError) as erreur:
            # OSError couvre TimeoutError : le 05/12/2026, ComfyUI a accepté le graphe mais répondu après les 30 s
            # de `submit_workflow` ; l'exception non rattrapée arrêtait le script et laissait le travail tourner seul.
            rapport["pannes"].append("azimut %d : %s: %s" % (az, type(erreur).__name__, str(erreur)[:400]))
            continue
        deja[az] = image
        rapport["vues"].append({"azimut_deg": az, "invite": texte, "chemin": str(chemin),
                                "brute": str(brute_chemin), "detouree": detourage, "taille": list(brute.size),
                                "duree_s": round(time.time() - t, 1),
                                "orientation": {"partenaire": partenaire_miroir(az), "essais": essais,
                                                "verdict": (max(essais, key=lambda e: -2 if e.get("g") is None else e["g"])["verdict"]
                                                            if essais else "sans partenaire")}})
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
    a.add_argument("--partenaire", action="append", default=[], metavar="AZ=CHEMIN",
                   help="vue déjà faite servant au contrôle d'orientation (ex. 90=vue_090.png)")
    a.add_argument("--sans-controle", action="store_true", help="pas de contrôle d'orientation")
    a.add_argument("--sans-detourage", action="store_true",
                   help="écrit seulement la vue brute ; détourer ensuite à part, Qwen-Image-Edit déchargé")
    o = a.parse_args(sys.argv[1:] if arguments is None else arguments)
    azimuts = [int(x) for x in o.azimuts.split(",") if x.strip()]
    inconnus = [x for x in azimuts if x not in AZIMUTS]
    if inconnus:
        print(json.dumps({"erreur": "azimuts hors de la LoRA : %s" % inconnus}))
        return 2
    r = generer(o.face, o.dossier, azimuts, elevation=o.elevation, distance=o.distance, graine=o.graine,
                detourage=not o.sans_detourage, controle=not o.sans_controle,
                partenaires={int(x.split("=", 1)[0]): x.split("=", 1)[1] for x in o.partenaire})
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["vues"] and not r["pannes"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
