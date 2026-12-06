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
  5. BVH au gabarit de MoMask par visualization/joints2bvh.py (cinématique inverse, pieds recalés : variante « ik »
     de hymotion_to_bvh.py et de mouvement_source.py), dans l'environnement conda de MoMask.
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
CAMERAS = ("statique", "simplevo", "dpvo")
DELAI_EXTRACTION_S = 4 * 3600.0   # s : la partie processeur (ViT-H deux fois) est lente ; borne de garde seulement


# --------------------------------------------------------------------------------------------------------------------
# 1. préparation de la vidéo
# --------------------------------------------------------------------------------------------------------------------
def preparer_video(video: str | Path, sortie: str | Path, *, debut_s: float | None = None,
                   duree_s: float | None = None, cadence: float = CADENCE_GVHMR) -> dict[str, Any]:
    """Coupe (option) et ré-échantillonne `video` à `cadence` images/s, sans son. Rend la description de la sortie."""
    sortie = Path(sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y"]
    if debut_s:
        cmd += ["-ss", "%.3f" % float(debut_s)]
    cmd += ["-i", str(video)]
    if duree_s:
        cmd += ["-t", "%.3f" % float(duree_s)]
    cmd += ["-vf", "fps=%g" % cadence, "-an", "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", str(sortie)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0 or not sortie.is_file():
        raise RuntimeError("ffmpeg n'a pas préparé la vidéo : %s" % (p.stderr or "").strip()[-800:])
    return {"video": str(sortie), "cadence": cadence, "debut_s": debut_s, "duree_s": duree_s,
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
             temoins: list[str] | None = None, controle: bool = False,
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
    prep = preparer_video(video, dossier / "entree_30ips.mp4", debut_s=debut_s, duree_s=duree_s)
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

    pos, conv = convention_humanml3d(ext["articulations"])
    pos = reechantillonner(pos, float(ext["cadence"]))
    rapport["convention"] = {**conv, "images": int(len(pos)), "cadence": CADENCE_SORTIE,
                             "taille_m": round(float(np.ptp(pos[0, :, 1])), 4)}

    t2 = time.time()
    bvh = dossier / ("%s_ik.bvh" % Path(video).stem)
    b = (convertisseur or ecrire_bvh_momask)(pos, bvh)
    rapport["temps_s"]["bvh"] = round(time.time() - t2, 1)
    if not b.get("ok"):
        rapport["motif"] = b.get("motif")
        _ecrire(dossier / "rapport.json", rapport)
        return rapport
    rapport["bvh"] = b["bvh"]

    t3 = time.time()
    plante = dossier / ("%s_ik_appuis.bvh" % Path(video).stem)
    ap = am.nettoyer_appuis(b["bvh"], plante)
    rapport["appuis"] = ap
    rapport["temps_s"]["appuis"] = round(time.time() - t3, 1)
    final = Path(ap["sortie"]) if ap.get("adopte") and ap.get("sortie") else Path(b["bvh"])
    rapport["bvh_final"] = str(final)
    rapport["juge_final"] = am._resume(sm.mesurer(final))

    if phrase:
        from juge_3d import phrase_mouvement as pm
        textes = [phrase] + [t for t in (temoins or []) if t != phrase]
        bvhs = {"ik": b["bvh"]}
        if final != Path(b["bvh"]):
            bvhs["appuis"] = str(final)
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
    a.add_argument("--phrase", default=None, help="phrase que le mouvement doit porter (anglais, évaluateur HumanML3D)")
    a.add_argument("--temoin", action="append", default=[], help="phrase témoin (répétable)")
    a.add_argument("--controle", action="store_true",
                   help="rendre aussi la vidéo de contrôle (corps reconstruit sur la vidéo ; demande le modèle SMPL)")
    x = a.parse_args(arguments)
    r = extraire(x.video, x.dossier, appareil=x.appareil, camera=x.camera, debut_s=x.debut, duree_s=x.duree,
                 phrase=x.phrase, temoins=x.temoin, controle=x.controle, extracteur=_extracteur(x.extracteur))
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
