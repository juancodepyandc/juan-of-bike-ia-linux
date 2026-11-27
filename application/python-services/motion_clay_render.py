#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""motion_clay_render — le MOUVEMENT en argile, sans couleurs.

Pendant statique: {run}_GEOMETRIE.png (4 vues clay). Ici, la meme chose pour
l'ANIMATION: on rend N instants du mouvement en blanc mat (moteur Workbench,
matiere ignoree, cavites accentuees) et on assemble une planche-contact. Les
couleurs et textures masquent les defauts de deformation — dechirures aux
aisselles, plis qui traversent, pieds qui glissent. En argile, ils sautent aux
yeux.

Usage:
    python motion_clay_render.py --input <rigged.glb> --output <planche.png>
                                 [--frames 8] [--res 560]

Sortie: la planche PNG + le dossier <planche>_frames/ avec chaque instant.
Verifie que le mouvement est VISIBLE (les instants different) — sinon erreur.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_BLENDER_CANDIDATES = [
    os.path.expanduser("~/.local/bin/blender"),
    "/usr/bin/blender", "/snap/bin/blender", "blender",
]

_SCRIPT = r'''
import bpy, sys, os, math, json
argv = sys.argv[sys.argv.index("--") + 1:]
src, out_dir, n_frames, res = argv[0], argv[1], int(argv[2]), int(argv[3])

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
sc = bpy.context.scene

# GARDE ALPHA: TRELLIS encode les cheveux en semi-transparent (alpha ~69 sur
# la tete du guerrier, mesure) mais exporte OPAQUE. Cycles honore l'entree
# Alpha du Principled -> la chevelure entiere disparaitrait au rendu. On force
# l'opacite sur tous les materiaux importes.
for _m in bpy.data.materials:
    if not _m.use_nodes:
        continue
    for _n in _m.node_tree.nodes:
        if _n.type == "BSDF_PRINCIPLED" and "Alpha" in _n.inputs:
            for _lk in list(_n.inputs["Alpha"].links):
                _m.node_tree.links.remove(_lk)
            _n.inputs["Alpha"].default_value = 1.0
    try:
        _m.blend_method = "OPAQUE"
    except Exception:
        pass


# Etendue de l'animation: la plus longue action importee, bornes comprises (un
# clip exporte a partir de 0 s s'importe a partir de l'image 0, pas 1).
f_start, f_end = None, None
for a in bpy.data.actions:
    try:
        a0, a1 = a.frame_range
        f_start = int(math.floor(a0)) if f_start is None else min(f_start, int(math.floor(a0)))
        f_end = int(math.ceil(a1)) if f_end is None else max(f_end, int(math.ceil(a1)))
    except Exception:
        pass
if f_start is None:
    f_start, f_end = 1, 2
f_end = max(f_end, f_start + 1)
sc.frame_start, sc.frame_end = f_start, f_end

meshes = [o for o in bpy.data.objects if o.type == "MESH"]
if not meshes:
    print("CLAY_FAIL: aucun maillage")
    sys.exit(2)

import numpy as np

# CADRAGE QUI SUIT LE SUJET (21/11/2026). L'ancien cadre englobait la boite 3D
# de trois instants (debut, milieu, fin) et prenait son plus grand cote, profondeur
# et trajet compris : un sujet qui se deplace de 2,5 fois sa taille (banc de
# l'escrimeuse) n'occupait plus que 12 % de la hauteur de chaque vignette.
# Loi : la camera de face (orthographique, elle regarde +Y) se centre a chaque
# instant rendu sur l'enveloppe FRONTALE (x, z) du sujet a cet instant ; l'echelle
# est COMMUNE a toutes les vignettes, celle de la plus grande enveloppe frontale
# vue sur le clip (les tailles restent comparables d'une vignette a l'autre). Le
# trajet du sujet n'est plus lu par la position dans la vignette : il est mesure
# (centre de l'enveloppe, rapporte a sa hauteur) et rendu dans le rapport.
# Enveloppe ROBUSTE : quantiles des sommets deformes, pas leurs extremes. Un
# sommet aux poids de peau defectueux peut partir a plusieurs metres (banc du
# 21/11/2026 : etirement max x17 000, cote de cadre 4,6 m pour un sujet de 1,8 m)
# et ecraser le sujet au quart de la vignette. Ce defaut est celui du juge
# (juge_3d.rig / juge_3d.mouvement : etirement) ; la planche montre le corps, et
# dit la part des sommets laisses hors cadre a chaque instant.
QUANTILE = 1e-3                                # definition : 1 sommet sur 1000 peut rester hors cadre de chaque cote
def enveloppe(fr):
    sc.frame_set(fr)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for o in meshes:
        ev = o.evaluated_get(dg)
        m = ev.to_mesh()
        n = len(m.vertices)
        if n:
            co = np.empty(n * 3, dtype=np.float64)
            m.vertices.foreach_get("co", co)
            mw = np.array(ev.matrix_world, dtype=np.float64)
            pts.append(co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3])
        ev.to_mesh_clear()
    if not pts:
        return np.full(3, np.inf), np.full(3, -np.inf), np.zeros((0, 3))
    pts = np.concatenate(pts)
    return np.quantile(pts, QUANTILE, axis=0), np.quantile(pts, 1.0 - QUANTILE, axis=0), pts

if n_frames < 2:
    n_frames = 2
images = sorted(set(f_start + int(round(k * (f_end - f_start) / float(n_frames - 1)))
                    for k in range(n_frames)))
envs, hors = {}, {}
for fr in images:
    lo, hi, pts = enveloppe(fr)
    envs[fr] = (lo, hi)
    hors[fr] = pts
if not all(np.all(np.isfinite(lo)) for lo, _ in envs.values()):
    print("CLAY_FAIL: enveloppe du sujet vide a un instant rendu")
    sys.exit(3)
# Plus grande enveloppe frontale du clip (largeur x, hauteur z), image carree.
cote = max(max(hi[0] - lo[0], hi[2] - lo[2]) for lo, hi in envs.values())
cote = max(cote, 1e-3)                         # definition : un sujet sans etendue reste rendable
MARGE = 1.10                                   # definition : 5 % de marge de chaque cote de la vignette
y_min = min(lo[1] for lo, _ in envs.values())
y_max = max(hi[1] for _, hi in envs.values())
recul = cote + (y_max - y_min)                 # devant tout le sujet, a tout instant rendu

bpy.ops.object.camera_add(location=(0.0, 0.0, 0.0))
cam = bpy.context.object
cam.rotation_euler = (math.pi / 2, 0.0, 0.0)
cam.data.type = "ORTHO"
cam.data.ortho_scale = cote * MARGE
cam.data.clip_start = 1e-3
cam.data.clip_end = 3.0 * recul + (y_max - y_min)
sc.camera = cam

hauteur_ref = max(hi[2] - lo[2] for lo, hi in envs.values()) or 1.0
c0 = None
trajet = 0.0
for fr in images:
    lo, hi = envs[fr]
    c = 0.5 * (lo + hi)
    c0 = c if c0 is None else c0
    trajet = max(trajet, float(np.linalg.norm((c - c0)[[0, 1]])) / hauteur_ref)
# Part des sommets hors du cadre carre de chaque vignette, et plus grand ecart (en cotes de vignette).
hors_cadre = []
for fr in images:
    lo, hi = envs[fr]
    c = 0.5 * (lo + hi)
    pts = hors[fr]
    d = np.abs(pts[:, [0, 2]] - c[[0, 2]]) / (0.5 * cote * MARGE)
    sortis = d.max(axis=1) > 1.0
    hors_cadre.append({"image": fr, "part": round(float(sortis.mean()), 6),
                       "ecart_max_en_cotes": round(float(0.5 * max(d.max() - 1.0, 0.0)), 3)})
hors = None
print("CLAY_CADRAGE " + json.dumps({
    "sommets_hors_cadre": hors_cadre,
    "images": images, "cote_vignette_m": round(float(cote * MARGE), 5),
    "trajet_horizontal_du_centre_sur_hauteur": round(trajet, 4),
    "trajet_en_pixels": round(trajet * hauteur_ref / (cote * MARGE) * res, 2),
    "occupation_hauteur_attendue": [round(float((envs[f][1][2] - envs[f][0][2]) / (cote * MARGE)), 4)
                                    for f in images]}))

# Workbench = rendu "argile" natif: matiere unique, cavites, pas d'eclairage a
# regler, rapide et deterministe.
sc.render.engine = "BLENDER_WORKBENCH"
sh = sc.display.shading
sh.light = "STUDIO"
sh.color_type = "SINGLE"
sh.single_color = (0.82, 0.82, 0.82)
sh.show_cavity = True
sh.show_object_outline = True
sc.display.render_aa = "8"
sc.render.resolution_x = res
sc.render.resolution_y = res
sc.render.film_transparent = False
sc.render.image_settings.file_format = "PNG"

os.makedirs(out_dir, exist_ok=True)
for fr in images:
    lo, hi = envs[fr]
    c = 0.5 * (lo + hi)
    cam.location = (float(c[0]), float(y_min - recul), float(c[2]))
    sc.frame_set(fr)
    sc.render.filepath = os.path.join(out_dir, "clay_%04d.png" % fr)
    bpy.ops.render.render(write_still=True)
print("CLAY_OK frames=%d f_end=%d" % (len(images), f_end))
'''


def _blender() -> str:
    envb = os.environ.get("AURORA_BLENDER")
    if envb and os.path.isfile(envb):
        return envb
    for c in _BLENDER_CANDIDATES:
        if os.path.isfile(c):
            return c
        w = shutil.which(c)
        if w:
            return w
    return "blender"


def render(input_glb: str, output_png: str, *, frames: int = 8,
           res: int = 560, timeout_s: int = 900) -> dict:
    if not os.path.isfile(input_glb):
        return {"ok": False, "error": "GLB introuvable: %s" % input_glb}
    out_png = Path(output_png)
    frames_dir = out_png.with_suffix("")  # <nom>_frames
    frames_dir = Path(str(frames_dir) + "_frames")
    frames_dir.mkdir(parents=True, exist_ok=True)
    for ancienne in frames_dir.glob("clay_*.png"):   # une planche ne mele jamais deux rendus
        ancienne.unlink()

    fd, script_path = tempfile.mkstemp(suffix="_clay.py")
    os.close(fd)
    Path(script_path).write_text(_SCRIPT, encoding="utf-8")
    try:
        proc = subprocess.run(
            [_blender(), "--background", "--python", script_path, "--",
             os.path.abspath(input_glb), str(frames_dir), str(frames),
             str(res)],
            capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "rendu argile: delai depasse"}
    finally:
        try:
            os.unlink(script_path)
        except Exception:  # noqa: BLE001
            pass

    if "CLAY_OK" not in (proc.stdout or ""):
        return {"ok": False,
                "error": (proc.stdout or proc.stderr or "")[-300:]}
    cadrage = {}
    for ligne in (proc.stdout or "").splitlines():
        if ligne.startswith("CLAY_CADRAGE "):
            try:
                cadrage = json.loads(ligne[len("CLAY_CADRAGE "):])
            except ValueError:
                cadrage = {"illisible": ligne[:200]}
    imgs = sorted(frames_dir.glob("clay_*.png"))
    if len(imgs) < 2:
        return {"ok": False, "error": "moins de 2 instants rendus"}

    # Planche-contact + preuve que le mouvement est VISIBLE. Un baker qui
    # "reussit" sur des images identiques est le piege deja paye 4 fois.
    try:
        from PIL import Image
        import numpy as np
        ims = [Image.open(p).convert("RGB") for p in imgs]
        w, h = ims[0].size
        cols = min(4, len(ims))
        rows = (len(ims) + cols - 1) // cols
        sheet = Image.new("RGB", (w * cols, h * rows), (16, 16, 20))
        for i, im in enumerate(ims):
            sheet.paste(im, ((i % cols) * w, (i // cols) * h))
        sheet.save(str(out_png))
        a = np.asarray(ims[0], dtype=float)
        b = np.asarray(ims[len(ims) // 2], dtype=float)
        moved = float(np.abs(a - b).mean())
        # Lisibilite mesuree sur les images rendues : part de la hauteur de la vignette
        # occupee par le sujet (pixels qui different du fond, lu au coin haut gauche).
        occupation = []
        for im in ims:
            px = np.asarray(im, dtype=float)
            sujet = np.abs(px - px[0, 0]).max(axis=2) > 8.0   # definition : 8/255, au-dessus de l'anticrenelage du fond uni
            lignes = np.flatnonzero(sujet.any(axis=1))
            occupation.append(round(float((lignes[-1] - lignes[0] + 1) / px.shape[0]), 4) if len(lignes) else 0.0)
        cadrage["occupation_hauteur_mesuree"] = occupation
    except Exception as exc:  # noqa: BLE001
        return {"ok": True, "sheet": None, "frames_dir": str(frames_dir),
                "frames": len(imgs),
                "note": "assemblage PIL indisponible: %r" % (exc,)}
    out = {"ok": True, "sheet": str(out_png), "frames_dir": str(frames_dir),
           "frames": len(imgs), "variation": round(moved, 2), "cadrage": cadrage}
    # Recentre a chaque instant, un sujet qui se deplace sans changer de pose donne des
    # vignettes identiques : son trajet (au moins un pixel de vignette) suffit a le voir bouger.
    if moved < 0.5 and float(cadrage.get("trajet_en_pixels") or 0.0) < 1.0:
        out["ok"] = False
        out["error"] = ("les instants du mouvement sont identiques "
                        "(variation %.2f/255): animation invisible" % moved)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--frames", type=int, default=8)
    ap.add_argument("--res", type=int, default=560)
    a = ap.parse_args()
    r = render(a.input, a.output, frames=a.frames, res=a.res)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
