#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""video_mouvement — d'une vidéo filmée au mouvement BVH du module (vidéo → SMPL-X → 22 articulations → BVH).

Chaîne, et pourquoi chaque étape :
  1. La vidéo est coupée (option) et ramenée à 30 images/s. GVHMR a été entraîné à 30 images/s (sa démo réécrit
     toute vidéo à 30 images/s SANS changer le nombre d'images : une vidéo à 50 images/s y serait vue 1,7 fois trop
     lente). Le ré-échantillonnage temporel par ffmpeg garde la durée vraie.
  2. GVHMR (Shen et al., SIGGRAPH Asia 2024, « World-Grounded Human Motion Recovery via Gravity-View Coordinates »)
     prédit les paramètres SMPL-X dans le repère du MONDE aligné sur la gravité (Y vers le haut) : global_orient,
     body_pose, transl, betas. On exécute la partie prédiction de tools/demo/demo.py (suivi YOLO, ViTPose,
     caractéristiques ViT de HMR2, puis le réseau), SANS le rendu : le rendu seul réclame le modèle SMPL (ses faces) ;
     la prédiction n'a besoin que de SMPL-X. Le dépôt de GVHMR n'est pas modifié : ce pont l'importe.
     Caméra : statique par défaut (option `-s` de la démo, rotation caméra = identité) ; `simplevo` (odométrie SIFT de
     la démo) ou `dpvo` quand la caméra bouge.
  3. Les 22 premières articulations de SMPL-X suivent l'ordre de SMPL (corps : bassin … poignets) ; ce sont celles de
     HumanML3D. Elles sont mises dans la convention de HumanML3D (Guo et al., CVPR 2022, motion_representation) :
     sol à la plus basse articulation du clip, racine de la première image à l'origine du plan, première image tournée
     face à +Z (direction avant = haut × (hanches + épaules) moyennées). Le corps garde sa propre taille (pas de mise à
     l'échelle), sa trajectoire et ses rotations au sol.
  4. Ré-échantillonnage à 20 images/s (cadence de HumanML3D et de MoMask) par interpolation linéaire des POSITIONS.
  5. BVH au gabarit de MoMask, deux candidats jugés :
     - « rotations » (ajout du 06/12/2026) : les rotations de l'extracteur (SMPL-X global_orient + body_pose, chaîne
       cinématique de SMPL), recalées sur la pose de repos du gabarit et ré-échantillonnées par interpolation
       sphérique. Cause racine corrigée : la voie « ik » JETAIT ces rotations et les recalculait depuis les seules
       positions ; or les positions ne déterminent ni la torsion d'un segment qui n'a qu'un enfant (pied : 63° en une
       image au tennis, quand GVHMR ne tourne le pied que de 33° au plus) ni l'orientation du bassin quand le corps
       passe la tête en bas (saltos : 135° en une image, quand l'orientation globale de GVHMR ne tourne que de 46° au
       plus, à 30 images/s). Recalage : pour chaque os j, A_j est la rotation qui porte les directions de repos du
       gabarit vers ses enfants sur celles du corps SMPL au repos (Kabsch ; arc le plus court pour un seul enfant ;
       celle du parent pour une extrémité) ; la rotation monde du gabarit est W_j = G_j·A_j, si bien que chaque
       segment du gabarit prend exactement la direction mesurée, torsion comprise ;
     - « ik » : visualization/joints2bvh.py (cinématique inverse, pieds recalés : variante « ik » de
       hymotion_to_bvh.py et de mouvement_source.py), dans l'environnement conda de MoMask. Seule voie quand
       l'extracteur ne rend que des positions.
     Le juge de la source tranche après les appuis : utilisable d'abord, puis le moins de défauts francs, puis le plus
     petit saut par image.
  6. Le BVH passe par appuis_mouvement.nettoyer_appuis (appuis plantés, juge de la source avant/après) et, si une
     phrase est donnée, par juge_3d.phrase_mouvement (distance texte↔mouvement contre des phrases témoins).

Usage :
    python video_mouvement.py VIDEO --dossier D [--appareil cpu|cuda] [--debut S] [--duree S]
                              [--camera statique|simplevo|dpvo] [--phrase TEXTE] [--temoin TEXTE ...] [--controle]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

SCHEMA = "aurora.video-mouvement.v1"

EXTERNES = Path.home() / ".local" / "share" / "auroraia" / "external"
GVHMR = Path(os.environ.get("AURORA_GVHMR_HOME") or EXTERNES / "GVHMR")
GVHMR_PYTHON = Path(os.environ.get("AURORA_GVHMR_PYTHON")
                    or Path.home() / ".local" / "share" / "auroraia" / "envs" / "gvhmr" / "bin" / "python")

CADENCE_GVHMR = 30.0     # images/s : cadence d'entraînement de GVHMR (tools/demo/demo.py écrit la vidéo à fps=30)
CADENCE_SORTIE = 20.0    # images/s : cadence de HumanML3D et de MoMask (le gabarit du module)
ARTICULATIONS = 22       # corps de SMPL / SMPL-X (les 22 premières de SMPL-X, ordre de SMPL)
# indices dans l'ordre de SMPL : hanche droite, hanche gauche, épaule droite, épaule gauche (HumanML3D, face_joint_indx)
HANCHE_D, HANCHE_G, EPAULE_D, EPAULE_G = 2, 1, 17, 16
# chaîne cinématique de SMPL (22 articulations du corps), et ordre des articulations du gabarit de MoMask
# (visualization/joints2bvh.py, re_order) : articulation i du BVH = articulation SMPL_DU_GABARIT[i]
PARENTS_SMPL = (-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19)
SMPL_DU_GABARIT = (0, 1, 4, 7, 10, 2, 5, 8, 11, 3, 6, 9, 12, 15, 13, 16, 18, 20, 14, 17, 19, 21)
CAMERAS = ("statique", "simplevo", "dpvo")
DELAI_EXTRACTION_S = 4 * 3600.0   # s : la partie processeur (ViT-H deux fois) est lente ; borne de garde seulement


# --------------------------------------------------------------------------------------------------------------------
# 1. préparation de la vidéo
# --------------------------------------------------------------------------------------------------------------------
def preparer_video(video: str | Path, sortie: str | Path, *, debut_s: float | None = None,
                   duree_s: float | None = None, cadence: float = CADENCE_GVHMR,
                   recadrage: tuple[float, float, float, float] | None = None) -> dict[str, Any]:
    """Coupe (option) et ré-échantillonne `video` à `cadence` images/s, sans son. Rend la description de la sortie.
    `recadrage` (x, y, largeur, hauteur en fractions de l'image) : garde la seule personne à reconstruire quand la
    vidéo en montre plusieurs (le suivi de GVHMR et de FlowHMR ne garde qu'une piste, pas forcément la bonne)."""
    sortie = Path(sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y"]
    if debut_s:
        cmd += ["-ss", "%.3f" % float(debut_s)]
    cmd += ["-i", str(video)]
    if duree_s:
        cmd += ["-t", "%.3f" % float(duree_s)]
    filtre = "fps=%g" % cadence
    if recadrage:
        x, y, w, h = (float(v) for v in recadrage)
        filtre = "crop=trunc(iw*%g/2)*2:trunc(ih*%g/2)*2:iw*%g:ih*%g,%s" % (w, h, x, y, filtre)
    cmd += ["-vf", filtre, "-an", "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", str(sortie)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0 or not sortie.is_file():
        raise RuntimeError("ffmpeg n'a pas préparé la vidéo : %s" % (p.stderr or "").strip()[-800:])
    return {"video": str(sortie), "cadence": cadence, "debut_s": debut_s, "duree_s": duree_s, "recadrage": recadrage,
            "source": _decrire_video(video), "preparee": _decrire_video(sortie)}


def _decrire_video(video: str | Path) -> dict[str, Any]:
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                        "stream=width,height,r_frame_rate,nb_read_packets:format=duration", "-of", "json",
                        str(video)], capture_output=True, text=True)
    try:
        d = json.loads(p.stdout or "{}")
        s = (d.get("streams") or [{}])[0]
        n, q = (s.get("r_frame_rate") or "0/1").split("/")
        return {"largeur": s.get("width"), "hauteur": s.get("height"),
                "cadence": round(float(n) / max(float(q), 1.0), 3), "images": int(s.get("nb_read_packets") or 0),
                "duree_s": float((d.get("format") or {}).get("duration") or 0.0)}
    except (ValueError, TypeError, ZeroDivisionError):
        return {}


# --------------------------------------------------------------------------------------------------------------------
# 2. GVHMR : prédiction seule, dans son environnement
# --------------------------------------------------------------------------------------------------------------------
# Exécuté par l'interpréteur du venv de GVHMR, dans le dossier de GVHMR. Sur processeur, les .cuda() écrits en dur dans
# le code de GVHMR (préparation, modèle) deviennent sans effet et YOLO est lancé sur le processeur ; la carte est en
# plus masquée par CUDA_VISIBLE_DEVICES vide (le pont ne peut donc pas l'occuper par erreur).
_PROGRAMME_GVHMR = r'''
import json, os, sys, time
spec = json.load(open(sys.argv[1], encoding="utf-8"))
import torch
processeur = spec["appareil"] == "cpu"
if processeur:
    torch.Tensor.cuda = lambda self, *a, **k: self
    torch.nn.Module.cuda = lambda self, *a, **k: self
    # les modules Lightning (HMR2, le réseau de GVHMR) redéfinissent .cuda() dans leur mélange de dispositif
    for _m in ("lightning_fabric.utilities.device_dtype_mixin", "lightning.fabric.utilities.device_dtype_mixin"):
        try:
            __import__(_m, fromlist=["_DeviceDtypeModuleMixin"])._DeviceDtypeModuleMixin.cuda = (
                lambda self, *a, **k: self)
        except ImportError:
            pass
    from ultralytics import YOLO
    _suivre = YOLO.track
    def _suivre_processeur(self, *a, **k):
        k["device"] = "cpu"
        return _suivre(self, *a, **k)
    YOLO.track = _suivre_processeur
    torch.set_num_threads(int(os.environ.get("OMP_NUM_THREADS", "8")))
import shutil
from pathlib import Path
import hydra
from hydra import initialize_config_module, compose
from hmr4d.configs import register_store_gvhmr
from hmr4d.utils.net_utils import detach_to_cpu
from hmr4d.utils.smplx_utils import make_smplx
import tools.demo.demo as demo

camera = spec["camera"]
with initialize_config_module(version_base="1.3", config_module="hmr4d.configs"):
    register_store_gvhmr()
    cfg = compose(config_name="demo", overrides=[
        "video_name=%s" % spec["nom"], "static_cam=%s" % (camera == "statique"), "verbose=False",
        "use_dpvo=%s" % (camera == "dpvo"), "output_root=%s" % spec["racine"]])
Path(cfg.output_dir).mkdir(parents=True, exist_ok=True)
Path(cfg.preprocess_dir).mkdir(parents=True, exist_ok=True)
if not Path(cfg.video_path).exists():
    shutil.copyfile(spec["video"], cfg.video_path)
temps = {}
t0 = time.time()
demo.run_preprocess(cfg)
temps["pretraitement_s"] = round(time.time() - t0, 1)
data = demo.load_data_dict(cfg)
t1 = time.time()
if not Path(cfg.paths.hmr4d_results).exists():
    model = hydra.utils.instantiate(cfg.model, _recursive_=False)
    model.load_pretrained_model(cfg.ckpt_path)
    model = model.eval().to("cpu" if processeur else "cuda")
    pred = detach_to_cpu(model.predict(data, static_cam=(camera == "statique")))
    torch.save(pred, cfg.paths.hmr4d_results)
pred = torch.load(cfg.paths.hmr4d_results)
temps["reseau_s"] = round(time.time() - t1, 1)
g = {k: v.float() for k, v in pred["smpl_params_global"].items()}
corps = make_smplx("supermotion")
with torch.no_grad():
    sortie = corps(**g)
articulations = sortie.joints[:, :22].numpy()
import numpy as np
np.savez(spec["sortie"], articulations=articulations, cadence=float(spec["cadence"]),
         **{"smplx_" + k: v.numpy() for k, v in g.items()})
if spec.get("controle"):
    # vidéo de contrôle : le corps reconstruit (maillage SMPL, d'où le besoin du modèle SMPL) posé sur la vidéo
    # d'origine, par le rendu de la démo (render_incam) ; sur processeur, son moteur de rendu est créé sur le processeur
    if processeur:
        _Rendu = demo.Renderer
        demo.Renderer = lambda *a, **k: _Rendu(*a, **{**k, "device": "cpu"})

    class _Ecrivain:
        """Écrivain vidéo par un tuyau vers ffmpeg : celui de la démo (greffon pyav d'imageio) réaffecte la largeur
        du flux à chaque image, ce que PyAV récent refuse une fois le codec ouvert."""
        def __init__(self, chemin, fps=30, crf=17):
            self.chemin, self.fps, self.crf, self.p = str(chemin), fps, crf, None
        def write_frame(self, img):
            import subprocess
            import numpy as np
            img = np.ascontiguousarray(img, dtype=np.uint8)
            if self.p is None:
                h, w = img.shape[:2]
                self.p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                                           "-s", "%dx%d" % (w, h), "-r", str(self.fps), "-i", "-", "-c:v", "libx264",
                                           "-crf", str(self.crf), "-pix_fmt", "yuv420p",
                                           "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", self.chemin],
                                          stdin=subprocess.PIPE)
            self.p.stdin.write(img.tobytes())
        def close(self):
            if self.p is not None:
                self.p.stdin.close()
                self.p.wait()

    demo.get_writer = lambda chemin, fps=30, crf=17: _Ecrivain(chemin, fps, crf)
    t2 = time.time()
    try:
        demo.render_incam(cfg)
        temps["controle_video"] = str(cfg.paths.incam_video)
    except Exception as exc:  # la vidéo de contrôle ne doit pas faire perdre le mouvement déjà extrait
        temps["controle_echec"] = "%s: %s" % (type(exc).__name__, str(exc)[:300])
    temps["controle_s"] = round(time.time() - t2, 1)
pic = 0.0
if not processeur and torch.cuda.is_available():
    pic = torch.cuda.max_memory_allocated() / 1024 ** 3
print("GVHMR_OK " + json.dumps({"images": int(articulations.shape[0]), "temps": temps, "carte_max_go": round(pic, 2)}),
      flush=True)
'''


def extraire_gvhmr(video: str | Path, dossier: str | Path, *, appareil: str = "cpu", camera: str = "statique",
                   cadence: float = CADENCE_GVHMR, controle: bool = False) -> dict[str, Any]:
    """Lance GVHMR (prédiction seule) dans son venv. Rend {ok, articulations (T,22,3), cadence, smplx, journal}."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    if camera not in CAMERAS:
        raise ValueError("caméra inconnue : %s (attendu : %s)" % (camera, ", ".join(CAMERAS)))
    manquants = [str(p) for p in (GVHMR_PYTHON, GVHMR / "tools" / "demo" / "demo.py",
                                  GVHMR / "inputs" / "checkpoints" / "gvhmr" / "gvhmr_siga24_release.ckpt",
                                  GVHMR / "inputs" / "checkpoints" / "body_models" / "smplx") if not p.exists()]
    if controle and not (GVHMR / "inputs" / "checkpoints" / "body_models" / "smpl" / "SMPL_NEUTRAL.pkl").exists():
        manquants.append("body_models/smpl/SMPL_NEUTRAL.pkl (modèle SMPL, pour la vidéo de contrôle seulement)")
    if manquants:
        return {"ok": False, "motif": "GVHMR incomplet (manquent : %s)" % ", ".join(manquants)}
    spec = {"video": str(Path(video).resolve()), "nom": Path(video).stem, "racine": str((dossier / "gvhmr").resolve()),
            "camera": camera, "appareil": appareil, "cadence": cadence,
            "sortie": str((dossier / "gvhmr_monde.npz").resolve()), "controle": bool(controle)}
    chemin_spec = dossier / "gvhmr_spec.json"
    chemin_spec.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    # TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD : depuis torch 2.6, torch.load refuse par défaut les objets picklés ; les poids
    # de GVHMR (yolov8x.pt d'ultralytics 8.2, ses propres .pt de prétraitement) en sont : fichiers locaux, vérifiés à la
    # taille près contre leur miroir au téléchargement.
    env = {**os.environ, "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS", "8"), "PYTHONNOUSERSITE": "1",
           "TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD": "1"}
    if appareil == "cpu":
        env["CUDA_VISIBLE_DEVICES"] = ""
    import resource
    t0 = time.time()
    try:
        p = subprocess.run([str(GVHMR_PYTHON), "-c", _PROGRAMME_GVHMR, str(chemin_spec)], cwd=str(GVHMR), env=env,
                           capture_output=True, text=True, timeout=DELAI_EXTRACTION_S)
        texte, code = (p.stdout or "") + "\n" + (p.stderr or ""), p.returncode
    except subprocess.TimeoutExpired:
        texte, code = "délai dépassé (%ds)" % DELAI_EXTRACTION_S, -1
    duree = time.time() - t0
    pic = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024.0 / 1024.0
    journal = dossier / "gvhmr.log"
    journal.write_text(texte + "\nAURORA_COUT duree_s=%.1f memoire_vive_max_go=%.2f code=%s\n" % (duree, pic, code),
                       encoding="utf-8")
    info = {}
    for ligne in texte.splitlines():
        if ligne.startswith("GVHMR_OK "):
            info = json.loads(ligne[len("GVHMR_OK "):])
    sortie = Path(spec["sortie"])
    if code != 0 or not sortie.is_file():
        return {"ok": False, "motif": "GVHMR a échoué (code %s) : %s" % (code, texte.strip()[-1500:]),
                "journal": str(journal)}
    d = np.load(sortie)
    return {"ok": True, "articulations": np.asarray(d["articulations"], dtype=np.float64),
            "cadence": float(d["cadence"]), "journal": str(journal), "npz": str(sortie),
            "cout": {"duree_s": round(duree, 1), "memoire_vive_max_go": round(pic, 2), **info}}


# --------------------------------------------------------------------------------------------------------------------
# 3-4. convention de HumanML3D et cadence du module
# --------------------------------------------------------------------------------------------------------------------
def convention_humanml3d(articulations: np.ndarray) -> tuple[np.ndarray, dict[str, Any]]:
    """(T,22,3), Y vers le haut → sol à y=0, racine de la 1re image à l'origine du plan, 1re image face à +Z.
    Même règle que motion_representation.ipynb de HumanML3D (process_file : sol, origine, face_joint_indx)."""
    p = np.asarray(articulations, dtype=np.float64).copy()
    if p.ndim != 3 or p.shape[1] < ARTICULATIONS or p.shape[2] != 3:
        raise ValueError("articulations attendues (T, ≥22, 3), reçu %s" % (p.shape,))
    p = p[:, :ARTICULATIONS]
    sol = float(p[:, :, 1].min())
    p[:, :, 1] -= sol
    origine = p[0, 0].copy()
    origine[1] = 0.0
    p -= origine
    travers = (p[0, HANCHE_D] - p[0, HANCHE_G]) + (p[0, EPAULE_D] - p[0, EPAULE_G])
    avant = np.cross(np.array([0.0, 1.0, 0.0]), travers)
    avant[1] = 0.0
    n = float(np.linalg.norm(avant))
    angle = 0.0
    if n > 1e-9:
        avant /= n
        # rotation autour de Y qui amène `avant` sur +Z
        angle = float(np.arctan2(avant[0], avant[2]))
        c, s = np.cos(-angle), np.sin(-angle)
        r = np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])
        p = p @ r.T
    return p, {"sol_m": round(sol, 5), "origine_m": [round(float(x), 5) for x in origine],
               "lacet_initial_deg": round(float(np.degrees(angle)), 2)}


def reechantillonner(positions: np.ndarray, cadence: float, cible: float = CADENCE_SORTIE) -> np.ndarray:
    """Interpolation linéaire des positions de `cadence` à `cible` images/s (durée gardée)."""
    p = np.asarray(positions, dtype=np.float64)
    if abs(cadence - cible) < 1e-9 or len(p) < 2:
        return p.copy()
    t = np.arange(len(p)) / float(cadence)
    tn = np.arange(0.0, t[-1] + 1e-9, 1.0 / float(cible))
    plat = p.reshape(len(p), -1)
    return np.stack([np.interp(tn, t, plat[:, k]) for k in range(plat.shape[1])], axis=1).reshape(len(tn),
                                                                                                    *p.shape[1:])


# --------------------------------------------------------------------------------------------------------------------
# 5. BVH au gabarit de MoMask
# --------------------------------------------------------------------------------------------------------------------
def _rotvec(v: np.ndarray) -> np.ndarray:
    from scipy.spatial.transform import Rotation
    return Rotation.from_rotvec(np.asarray(v, dtype=np.float64).reshape(-1, 3)).as_matrix().reshape(
        *np.shape(v)[:-1], 3, 3)


def rotations_extracteur(extraction: dict[str, Any]) -> np.ndarray | None:
    """Rotations MONDE (T, 22, 3, 3) des articulations de SMPL que l'extracteur a prédites (SMPL-X : global_orient,
    body_pose des 21 articulations suivantes, chaîne de SMPL), dans le repère de ses articulations ; None si
    l'extracteur ne rend que des positions."""
    npz = extraction.get("npz")
    if not npz or not Path(npz).is_file():
        return None
    d = np.load(npz)
    if "smplx_global_orient" not in d or "smplx_body_pose" not in d:
        return None
    go = np.asarray(d["smplx_global_orient"], dtype=np.float64)
    bp = np.asarray(d["smplx_body_pose"], dtype=np.float64).reshape(len(go), -1, 3)
    if bp.shape[1] < ARTICULATIONS - 1:
        return None
    locales = np.concatenate([_rotvec(go)[:, None], _rotvec(bp[:, :ARTICULATIONS - 1])], axis=1)
    monde = np.empty_like(locales)
    for j, q in enumerate(PARENTS_SMPL):
        monde[:, j] = locales[:, j] if q < 0 else monde[:, q] @ locales[:, j]
    return monde


def lacet(angle_deg: float) -> np.ndarray:
    """Rotation autour de +Y appliquée par convention_humanml3d (p ← p·Rᵀ) pour un lacet initial donné."""
    a = -np.radians(angle_deg)
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])


def _arc(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Rotation la plus courte qui porte la direction a sur la direction b."""
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    v, c = np.cross(a, b), float(np.dot(a, b))
    if c < -1.0 + 1e-9:
        axe = np.cross(a, [1.0, 0.0, 0.0])
        if np.linalg.norm(axe) < 1e-6:
            axe = np.cross(a, [0.0, 1.0, 0.0])
        axe /= np.linalg.norm(axe)
        return 2.0 * np.outer(axe, axe) - np.eye(3)
    vx = np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])
    return np.eye(3) + vx + vx @ vx / (1.0 + c)


def recalage_de_repos(articulations: np.ndarray, monde: np.ndarray, decalages: np.ndarray,
                      parents_gabarit: list[int]) -> np.ndarray:
    """A_j (22, 3, 3), indexé dans l'ordre du gabarit : porte les directions de repos du gabarit vers ses enfants sur
    celles du corps au repos, lues dans la vidéo (Gⱼ(t)ᵀ·(p_enfant − p_j), moyennées sur le clip)."""
    n = len(parents_gabarit)
    enfants = [[c for c in range(n) if parents_gabarit[c] == j] for j in range(n)]
    sm = np.array(SMPL_DU_GABARIT)
    a = np.repeat(np.eye(3)[None], n, axis=0)
    for j in range(n):
        if not enfants[j]:
            a[j] = a[parents_gabarit[j]] if parents_gabarit[j] >= 0 else np.eye(3)
            continue
        cibles, sources = [], []
        for c in enfants[j]:
            d = np.einsum("tji,tj->ti", monde[:, sm[j]], articulations[:, sm[c]] - articulations[:, sm[j]])
            d = d.mean(axis=0)
            cibles.append(d / np.linalg.norm(d))
            sources.append(decalages[c] / np.linalg.norm(decalages[c]))
        if len(enfants[j]) == 1:
            a[j] = _arc(sources[0], cibles[0])
        else:
            h = np.array(sources).T @ np.array(cibles)
            u, _, vt = np.linalg.svd(h)
            dd = np.sign(np.linalg.det(vt.T @ u.T))
            a[j] = vt.T @ np.diag([1.0, 1.0, dd]) @ u.T
    # une extrémité prend le recalage de son parent, déjà calculé (l'ordre du gabarit range un parent avant ses enfants)
    for j in range(n):
        if not enfants[j] and parents_gabarit[j] >= 0:
            a[j] = a[parents_gabarit[j]]
    return a


def reechantillonner_rotations(monde: np.ndarray, cadence: float, cible: float = CADENCE_SORTIE) -> np.ndarray:
    """Interpolation sphérique (slerp) des rotations (T, J, 3, 3) de `cadence` à `cible` images/s, mêmes instants que
    `reechantillonner`."""
    from scipy.spatial.transform import Rotation, Slerp
    if abs(cadence - cible) < 1e-9 or len(monde) < 2:
        return monde.copy()
    t = np.arange(len(monde)) / float(cadence)
    tn = np.arange(0.0, t[-1] + 1e-9, 1.0 / float(cible))
    sortie = np.empty((len(tn),) + monde.shape[1:])
    for j in range(monde.shape[1]):
        sortie[:, j] = Slerp(t, Rotation.from_matrix(monde[:, j]))(tn).as_matrix()
    return sortie


def ecrire_bvh_rotations(positions: np.ndarray, monde: np.ndarray, recalage: np.ndarray, bvh: str | Path, *,
                         cadence: float = CADENCE_SORTIE, gabarit: str | Path | None = None) -> dict[str, Any]:
    """BVH au gabarit de MoMask depuis les rotations monde de SMPL (T, 22, 3, 3, ordre SMPL, déjà dans la convention
    du module) : Wⱼ = Gⱼ·Aⱼ, rotations locales Wₚᵀ·Wⱼ, racine au bassin, sol mesuré ramené à celui des positions."""
    import mouvement_source as ms
    from juge_3d import source_mouvement as sm
    import transfert_mouvement as tm
    bvh = Path(bvh).resolve()
    bvh.parent.mkdir(parents=True, exist_ok=True)
    modele = tm.lire_bvh(Path(gabarit) if gabarit else ms.MOMASK / "visualization" / "data" / "template.bvh")
    parents = list(modele["parents"])
    if len(parents) != ARTICULATIONS:
        return {"ok": False, "motif": "gabarit de %d articulations (22 attendues)" % len(parents)}
    w = monde[:, list(SMPL_DU_GABARIT)] @ recalage[None]
    locales = np.empty_like(w)
    for j, q in enumerate(parents):
        locales[:, j] = w[:, j] if q < 0 else np.swapaxes(w[:, q], -1, -2) @ w[:, j]
    racine = parents.index(-1)
    # Échelle de la racine : les segments ont les longueurs du gabarit, la trajectoire du bassin celles du corps filmé.
    # Sans mise à l'échelle, un pas du corps filmé n'est pas un pas des jambes du gabarit et les appuis glissent
    # (macarena du 06/12/2026 : glissement 0,044 taille/s contre 0,014 pour la cinématique inverse, qui plante ses
    # pieds). Loi du transfert de mouvement : le déplacement de la racine suit le rapport des longueurs de jambe
    # (hanche → genou → cheville, moyenne gauche / droite), le sol restant au sol.
    pos = np.asarray(positions, dtype=np.float64)
    dec = np.asarray(modele["decalages"], dtype=np.float64)
    jambe_gabarit, jambe_corps = [], []
    for j, q in enumerate(parents):
        enfants = [c for c, r in enumerate(parents) if r == j]
        if q >= 0 and parents[q] == racine and len(enfants) == 1 and \
                len([c for c, r in enumerate(parents) if r == enfants[0]]) == 1:
            genou = enfants[0]
            cheville = [c for c, r in enumerate(parents) if r == genou][0]
            if np.dot(dec[genou], [0.0, 1.0, 0.0]) < 0:       # une jambe descend de la hanche
                jambe_gabarit.append(np.linalg.norm(dec[genou]) + np.linalg.norm(dec[cheville]))
                sj, sg, sc = (SMPL_DU_GABARIT[x] for x in (j, genou, cheville))
                jambe_corps.append(float(np.mean(np.linalg.norm(pos[:, sg] - pos[:, sj], axis=1)
                                                 + np.linalg.norm(pos[:, sc] - pos[:, sg], axis=1))))
    echelle = float(np.mean(jambe_gabarit) / np.mean(jambe_corps)) if jambe_gabarit and np.mean(jambe_corps) > 0 \
        else 1.0
    pos_racine = pos[:, SMPL_DU_GABARIT[racine]] * echelle
    ms.ecrire_bvh({**modele, "chemin": modele["chemin"]}, locales, pos_racine, bvh)
    ms._corriger_cadence_bvh(bvh, cadence)
    # proportions du gabarit ≠ celles du corps filmé : le sol du fichier écrit est ramené à celui des positions
    haut = np.array([0.0, 1.0, 0.0])
    h = float(np.max(np.ptp(positions @ haut, axis=1))) if len(positions) else 0.0
    b = tm.lire_bvh(bvh)
    cin = tm.cinematique_bvh(b)
    ecart = sm.hauteur_du_sol(positions, 1.0 / float(cadence), h) - sm.hauteur_du_sol(cin["positions"],
                                                                                       float(b["pas_s"]), h)
    if abs(ecart) > 1e-6 * max(h, 1e-9):
        ms.ecrire_bvh(b, tm.locales_depuis_monde(cin["rotations"], b["parents"]),
                      cin["positions"][:, racine] + ecart * haut, bvh)
        ms._corriger_cadence_bvh(bvh, cadence)
    return {"ok": True, "bvh": str(bvh), "sol_ramene_m": round(float(ecart), 5), "echelle_racine": round(echelle, 5)}


_PROGRAMME_BVH = r'''
import json, sys
import numpy as np
spec = json.load(open(sys.argv[1], encoding="utf-8"))
from visualization.joints2bvh import Joint2BVHConvertor
conv = Joint2BVHConvertor()
pos = np.load(spec["positions"]).astype(np.float64)
conv.convert(pos, spec["bvh"], iterations=spec["iterations"], foot_ik=True)
print("BVH_OK", spec["bvh"], flush=True)
'''


def ecrire_bvh_momask(positions: np.ndarray, bvh: str | Path, *, cadence: float = CADENCE_SORTIE,
                      iterations: int = 20) -> dict[str, Any]:
    """Positions (T,22,3) ordre SMPL → BVH au gabarit de MoMask (cinématique inverse, pieds recalés).

    Le convertisseur de MoMask pose les pieds en appui sur y = 0 (remove_fs, force_on_floor) : un clip dont le sol
    est ailleurs voit ses jambes repliées par la cinématique inverse jusqu'à ce plan (banc du 06/12/2026 : sol à
    −0,22 m, corps accroupi de 20 cm). Le sol mesuré du clip est donc ramené à y = 0 pour la conversion, puis la
    racine du BVH écrit reprend sa hauteur d'origine : le clip reste dans son repère."""
    import mouvement_source as ms
    from juge_3d import source_mouvement as sm
    import transfert_mouvement as tm
    bvh = Path(bvh).resolve()
    bvh.parent.mkdir(parents=True, exist_ok=True)
    npy = bvh.with_suffix(".positions.npy")
    positions = np.asarray(positions, dtype=np.float64)
    haut = np.array([0.0, 1.0, 0.0])
    h = float(np.max(np.ptp(positions @ haut, axis=1))) if len(positions) else 0.0
    sol = sm.hauteur_du_sol(positions, 1.0 / float(cadence), h) if h > 0 else 0.0
    np.save(npy, (positions - sol * haut).astype(np.float32))
    code, texte = ms._executer_dans_env(ms.MOMASK_ENV, ms.MOMASK, _PROGRAMME_BVH,
                                        {"positions": str(npy), "bvh": str(bvh), "iterations": int(iterations),
                                         "dispositif": "cpu"},
                                        bvh.with_suffix(".conversion.log"), 1800.0)
    if code != 0 or not bvh.is_file():
        return {"ok": False, "motif": "conversion en BVH échouée (code %s) : %s" % (code, texte.strip()[-1200:])}
    # le gabarit écrit la racine en absolu dans ses canaux alors que la norme BVH lui ajoute l'OFFSET de l'en-tête
    # (−0,22 m) : le sol relu est donc mesuré dans le fichier écrit, et la racine décalée de l'écart au sol voulu
    b = tm.lire_bvh(bvh)
    cin = tm.cinematique_bvh(b)
    ecart = sol - sm.hauteur_du_sol(cin["positions"], float(b["pas_s"]), h)
    if abs(ecart) > 1e-6 * max(h, 1e-9):
        racine = list(b["parents"]).index(-1)
        ms.ecrire_bvh(b, tm.locales_depuis_monde(cin["rotations"], b["parents"]),
                      cin["positions"][:, racine] + ecart * haut, bvh)
    ms._corriger_cadence_bvh(bvh, cadence)
    return {"ok": True, "bvh": str(bvh), "sol_ramene_m": round(float(sol), 5)}


# --------------------------------------------------------------------------------------------------------------------
# chaîne complète
# --------------------------------------------------------------------------------------------------------------------
def extraire(video: str | Path, dossier: str | Path, *, appareil: str = "cpu", camera: str = "statique",
             debut_s: float | None = None, duree_s: float | None = None, phrase: str | None = None,
             recadrage: tuple[float, float, float, float] | None = None, temoins: list[str] | None = None, controle: bool = False,
             extracteur: Callable[..., dict[str, Any]] | None = None,
             convertisseur: Callable[..., dict[str, Any]] | None = None,
             evaluateur: Any | None = None) -> dict[str, Any]:
    """Vidéo → BVH du module, appuis plantés, mesures du juge avant/après. Écrit `dossier/rapport.json`."""
    import appuis_mouvement as am
    from juge_3d import source_mouvement as sm
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    rapport: dict[str, Any] = {"schema": SCHEMA, "video": str(video), "appareil": appareil, "camera": camera,
                               "ok": False, "motif": None, "temps_s": {}}
    t0 = time.time()
    prep = preparer_video(video, dossier / "entree_30ips.mp4", debut_s=debut_s, duree_s=duree_s, recadrage=recadrage)
    rapport["video_preparee"] = prep
    rapport["temps_s"]["preparation"] = round(time.time() - t0, 1)

    t1 = time.time()
    options = {"controle": True} if controle else {}
    ext = (extracteur or extraire_gvhmr)(prep["video"], dossier, appareil=appareil, camera=camera, **options)
    rapport["temps_s"]["extraction"] = round(time.time() - t1, 1)
    rapport["extraction"] = {k: v for k, v in ext.items() if k != "articulations"}
    if not ext.get("ok"):
        rapport["motif"] = ext.get("motif")
        _ecrire(dossier / "rapport.json", rapport)
        return rapport

    brutes = np.asarray(ext["articulations"], dtype=np.float64)[:, :ARTICULATIONS]
    pos, conv = convention_humanml3d(brutes)
    pos = reechantillonner(pos, float(ext["cadence"]))
    rapport["convention"] = {**conv, "images": int(len(pos)), "cadence": CADENCE_SORTIE,
                             "taille_m": round(float(np.ptp(pos[0, :, 1])), 4)}

    # Candidats : les rotations de l'extracteur (si elles existent), puis la cinématique inverse des positions.
    t2 = time.time()
    produits: dict[str, dict[str, Any]] = {}
    monde = rotations_extracteur(ext)
    if monde is not None and convertisseur is None:
        try:
            import mouvement_source as ms
            import transfert_mouvement as tm
            gabarit = tm.lire_bvh(ms.MOMASK / "visualization" / "data" / "template.bvh")
            recalage = recalage_de_repos(brutes, monde, np.asarray(gabarit["decalages"], dtype=np.float64),
                                         list(gabarit["parents"]))
            monde_c = reechantillonner_rotations(lacet(conv["lacet_initial_deg"])[None, None] @ monde,
                                                 float(ext["cadence"]))
            produits["rotations"] = ecrire_bvh_rotations(
                pos, monde_c, recalage, dossier / ("%s_rotations.bvh" % Path(video).stem))
        except Exception as erreur:  # noqa: BLE001 - une voie en panne est rapportée, l'autre continue
            produits["rotations"] = {"ok": False, "motif": "%s: %s" % (type(erreur).__name__, erreur)}
    produits["ik"] = (convertisseur or ecrire_bvh_momask)(pos, dossier / ("%s_ik.bvh" % Path(video).stem))
    rapport["temps_s"]["bvh"] = round(time.time() - t2, 1)
    rapport["candidats"] = {}
    for nom, b in produits.items():
        if not b.get("ok"):
            rapport["candidats"][nom] = {"ok": False, "motif": b.get("motif")}
            continue
        plante = Path(b["bvh"]).with_name(Path(b["bvh"]).stem + "_appuis.bvh")
        ap = am.nettoyer_appuis(b["bvh"], plante)
        final = Path(ap["sortie"]) if ap.get("adopte") and ap.get("sortie") else Path(b["bvh"])
        rapport["candidats"][nom] = {"ok": True, "bvh": b["bvh"], "appuis": ap, "bvh_final": str(final),
                                     "juge_final": am._resume(sm.mesurer(final))}
    valides = {n: c for n, c in rapport["candidats"].items() if c.get("ok")}
    if not valides:
        rapport["motif"] = "; ".join("%s : %s" % (n, c.get("motif")) for n, c in rapport["candidats"].items())
        _ecrire(dossier / "rapport.json", rapport)
        return rapport

    def rang(n: str) -> tuple:
        j = valides[n]["juge_final"]
        return (not j.get("utilisable"), len(j.get("francs") or []), j.get("saut_max_deg") or 0.0)

    voie = min(valides, key=rang)
    rapport["voie"] = voie
    rapport["bvh"] = valides[voie]["bvh"]
    rapport["appuis"] = valides[voie]["appuis"]
    rapport["bvh_final"] = valides[voie]["bvh_final"]
    rapport["juge_final"] = valides[voie]["juge_final"]
    final = Path(rapport["bvh_final"])

    if phrase:
        from juge_3d import phrase_mouvement as pm
        textes = [phrase] + [t for t in (temoins or []) if t != phrase]
        bvhs = {}
        for n, c in valides.items():
            bvhs[n] = c["bvh"]
            if c["bvh_final"] != c["bvh"]:
                bvhs[n + "_appuis"] = c["bvh_final"]
        t4 = time.time()
        m = pm.mesurer(bvhs, textes, evaluateur)
        rapport["temps_s"]["phrase"] = round(time.time() - t4, 1)
        rapport["phrase"] = m
    rapport["ok"] = True
    rapport["temps_s"]["total"] = round(time.time() - t0, 1)
    _ecrire(dossier / "rapport.json", rapport)
    return rapport


def _ecrire(chemin: Path, donnees: Any) -> None:
    import mouvement_source as ms
    ms._ecrire_json(chemin, donnees)


def _extracteur(nom: str) -> Callable[..., dict[str, Any]]:
    if nom == "flowhmr":
        import flowhmr_espace
        return flowhmr_espace.extraire_flowhmr
    return extraire_gvhmr


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("video")
    a.add_argument("--dossier", required=True)
    a.add_argument("--appareil", choices=("cpu", "cuda"), default="cpu")
    a.add_argument("--camera", choices=CAMERAS, default="statique")
    a.add_argument("--extracteur", choices=("gvhmr", "flowhmr"), default="gvhmr",
                   help="gvhmr (local) ou flowhmr (Espace des auteurs, voir flowhmr_espace.py)")
    a.add_argument("--debut", type=float, default=None, help="début de la coupe (s)")
    a.add_argument("--duree", type=float, default=None, help="durée de la coupe (s)")
    a.add_argument("--recadrage", type=float, nargs=4, default=None, metavar=("X", "Y", "L", "H"),
                   help="garde ce rectangle (fractions de l'image) : une seule personne à reconstruire")
    a.add_argument("--phrase", default=None, help="phrase que le mouvement doit porter (anglais, évaluateur HumanML3D)")
    a.add_argument("--temoin", action="append", default=[], help="phrase témoin (répétable)")
    a.add_argument("--controle", action="store_true",
                   help="rendre aussi la vidéo de contrôle (corps reconstruit sur la vidéo ; demande le modèle SMPL)")
    x = a.parse_args(arguments)
    r = extraire(x.video, x.dossier, appareil=x.appareil, camera=x.camera, debut_s=x.debut, duree_s=x.duree,
                 recadrage=x.recadrage, phrase=x.phrase, temoins=x.temoin, controle=x.controle, extracteur=_extracteur(x.extracteur))
    resume = {k: r.get(k) for k in ("ok", "motif", "temps_s", "convention", "bvh_final", "juge_final")}
    if r.get("appuis"):
        resume["appuis_avant"] = r["appuis"].get("avant")
        resume["appuis_apres"] = r["appuis"].get("apres")
    if r.get("phrase"):
        resume["phrase"] = {k: r["phrase"].get(k) for k in ("textes", "distances", "rangs", "motif")}
    print(json.dumps(resume, ensure_ascii=False, indent=1, default=str))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
