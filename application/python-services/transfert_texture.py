"""Porter le matériau PBR d'un modèle texturé sur une autre surface du même objet (un raffinage de sa forme).

Un raffineur de forme (Direct3D-V3, UltraShape) rend une géométrie nue : pour livrer, la texture du modèle d'origine
doit être portée sur la nouvelle surface. Cuisson « sélection vers actif » de Blender : depuis chaque point de la
nouvelle surface, décalé vers l'extérieur le long de sa normale (`cage`), un rayon part vers l'intérieur et lit le
canal du matériau d'origine là où il touche la surface d'origine. Les deux surfaces décrivent le même objet à
quelques millièmes de sa diagonale près (mesuré le 05/12/2026 : écart médian 0,1 à 1,2 % de la diagonale) : la
portée des rayons est donc une fraction de la diagonale, sans réglage par sujet.

Canaux portés, chacun cuit dans sa propre image puis assemblé comme l'écrit glTF :
- couleur de base (sRGB) et alpha quand le matériau d'origine n'est pas opaque ;
- rugosité et métal, réunis dans la texture métal-rugosité (G = rugosité, B = métal) ;
- émission, quand l'origine en porte.
La carte de normales d'origine n'est PAS portée : elle décrivait le relief qui manquait à l'ancienne surface, que
la surface raffinée porte désormais dans sa géométrie ; la recuire doublerait ce relief. Les constantes du
matériau (IOR, niveau spéculaire, double face) sont recopiées.

La nouvelle surface est dépliée par `atlas_8k.deplier` (sommets soudés, morceaux dépliés en parallèle, un seul
atlas de 8192² rempli au plus dense) et chaque canal y est cuit à 8192. Le xatlas direct d'avant (marge 8, un seul
morceau) ne finissait pas en 5 400 s sur les 626 110 faces du personnage (trois essais, 05/12/2026) ; atlas_8k le
déplie en 254 s.

    python transfert_texture.py ORIGINE_TEXTUREE.glb SURFACE.glb SORTIE.glb [--resolution 8192]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SCHEMA = "aurora.transfert-texture.v1"
# Portée des rayons, en fraction de la diagonale de la boîte de l'objet : la cage part à CAGE vers l'extérieur et
# le rayon cherche jusqu'à PORTEE. L'écart mesuré entre une surface et son raffinage reste sous 2 % (90e centile
# de la justesse sur le fauteuil, 05/12/2026 : 4 % pour UltraShape, qui n'est pas retenu) : 3 % et 6 % le couvrent.
CAGE = 0.03
PORTEE = 0.06
# Côté de l'atlas cuit : celui d'atlas_8k (8192). La source TRELLIS.2 est en 4096, à moitié vide ; la nouvelle surface
# reçoit toute la place pour que les étapes suivantes y écrivent du détail (fil des textures, 05/12/2026).
RESOLUTION = 8192

BLENDER_SCRIPT = r'''
import bpy, sys, json
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
src, tgt, out, res, cage_rel, portee_rel, venv_py, journal_path, mode_alpha, appareil, services = argv[:11]
res, cage_rel, portee_rel = int(res), float(cage_rel), float(portee_rel)
journal = {"etapes": []}

def _memoire():
    """Mémoire résidente de Blender (Mio) : actuelle et pic depuis l'étape précédente (VmHWM, remis à zéro par
    /proc/self/clear_refs). Pourquoi : la porte du 06/12/2026 a été tuée par le noyau avec Blender à 16 Gio sans
    que le journal dise quelle étape de ce script les tenait."""
    m = {}
    try:
        for l in open("/proc/self/status"):
            if l.startswith(("VmRSS:", "VmHWM:")):
                m[l.split(":")[0]] = round(int(l.split()[1]) / 1024, 1)
        with open("/proc/self/clear_refs", "w") as f:
            f.write("5")
    except OSError:
        pass
    return {"rss_mo": m.get("VmRSS"), "pic_etape_mo": m.get("VmHWM")}

def dire(**k):
    k["memoire_blender"] = _memoire()
    journal["etapes"].append(k)
    print("TRANSFERT_INFO: " + json.dumps(k), flush=True)
    json.dump(journal, open(journal_path, "w"))  # tenu à jour : un Blender tué laisse ses étapes finies

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
sources = [o for o in bpy.context.scene.objects if o.type == "MESH"]
avant = set(bpy.context.scene.objects)
bpy.ops.import_scene.gltf(filepath=tgt)
cibles = [o for o in bpy.context.scene.objects if o not in avant and o.type == "MESH"]
if not sources or len(cibles) != 1:
    dire(panne="sources %d, cibles %d (une seule surface cible attendue)" % (len(sources), len(cibles)))
    json.dump(journal, open(journal_path, "w")); sys.exit(3)
cible = cibles[0]
# La cible garde sa transformation monde : on l'applique aux sommets pour exporter des coordonnées monde.
bpy.ops.object.select_all(action="DESELECT")
cible.select_set(True)
bpy.context.view_layer.objects.active = cible
bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

# Diagonale de l'objet (monde), pour la portée des rayons.
import mathutils
pts = [cible.matrix_world @ mathutils.Vector(c) for c in cible.bound_box]
for s in sources:
    pts += [s.matrix_world @ mathutils.Vector(c) for c in s.bound_box]
lo = np.min(np.array([p[:] for p in pts]), axis=0); hi = np.max(np.array([p[:] for p in pts]), axis=0)
diag = float(np.linalg.norm(hi - lo))
dire(diagonale=diag, sources=len(sources))

# Dépliage xatlas de la cible (processus Python de l'application).
me = cible.data
import tempfile, subprocess as sp, os
if any(p.loop_total != 3 for p in me.polygons):
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.quads_convert_to_tris(); bpy.ops.object.mode_set(mode="OBJECT")
n = len(me.polygons)
faces = np.empty(n * 3, dtype=np.int64); me.polygons.foreach_get("vertices", faces)
co = np.empty(len(me.vertices) * 3, dtype=np.float64); me.vertices.foreach_get("co", co)
f_in = tempfile.mktemp(suffix=".npz"); f_out = tempfile.mktemp(suffix=".npz")
np.savez(f_in, v=co.reshape(-1, 3), f=faces.reshape(-1, 3))
# atlas_8k : sommets soudés, morceaux dépliés en parallèle, densité la plus forte qui tienne dans UN atlas de
# `res`² ; les faces gardent leur ordre, donc chaque coin de polygone Blender retrouve son UV.
code = ("import sys, json, numpy as np; sys.path.insert(0, %r); import atlas_8k; d = np.load(%r); "
        "s, r = atlas_8k.deplier([(d['v'], d['f'], None)], %d); "
        "np.savez(%r, faces=s[0]['faces'], uv=s[0]['uv']); print('ATLAS_RAPPORT=' + json.dumps("
        "{k: v for k, v in r.items() if k != 'essais'}))") % (services, f_in, res, f_out)
r = sp.run([venv_py, "-c", code], capture_output=True, text=True)
import resource
pic_depliage_mo = round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024, 1)
if r.returncode != 0 or not os.path.isfile(f_out):
    dire(panne="atlas_8k : " + (r.stderr or "")[-300:]); json.dump(journal, open(journal_path, "w")); sys.exit(4)
d = np.load(f_out)
uv = d["uv"].astype(np.float32)[d["faces"].astype(np.int64).reshape(-1)]
uv[:, 1] = 1.0 - uv[:, 1]                      # UV glTF (v vers le bas) -> UV Blender (v vers le haut)
rapport_atlas = next((json.loads(l.split("=", 1)[1]) for l in r.stdout.splitlines()
                      if l.startswith("ATLAS_RAPPORT=")), {})
for nom in [l.name for l in me.uv_layers]:
    me.uv_layers.remove(me.uv_layers[nom])
couche = me.uv_layers.new(name="UVMap")
couche.data.foreach_set("uv", uv.reshape(-1))
dire(depliage="atlas_8k", faces=n, atlas=rapport_atlas, pic_processus_depliage_mo=pic_depliage_mo)

# Matériau de la cible : une image par canal, nœud actif = l'image en cours de cuisson.
mat_c = bpy.data.materials.new("matiere_raffinee"); mat_c.use_nodes = True
me.materials.clear(); me.materials.append(mat_c)
nt_c = mat_c.node_tree
bsdf_c = next(nd for nd in nt_c.nodes if nd.type == "BSDF_PRINCIPLED")

def bsdf_de(m):
    if m is None or not m.use_nodes:
        return None
    return next((nd for nd in m.node_tree.nodes if nd.type == "BSDF_PRINCIPLED"), None)

mats_s = [m for s in sources for m in s.data.materials if bsdf_de(m) is not None]
if not mats_s:
    dire(panne="aucun matériau Principled sur l'origine"); json.dump(journal, open(journal_path, "w")); sys.exit(5)
b0 = bsdf_de(mats_s[0])
# L'opacité se lit dans le glTF d'origine (`alphaMode`) : l'importeur de Blender relie l'alpha de l'image de
# couleur même quand le matériau est OPAQUE (mesuré le 05/12/2026 sur le personnage).
opaque = mode_alpha == "OPAQUE"
emet = any(bsdf_de(m).inputs["Emission Color"].is_linked and bsdf_de(m).inputs["Emission Strength"].default_value > 0
           for m in mats_s)

sc = bpy.context.scene
sc.render.engine = "CYCLES"
# La carte graphique quand elle répond (la cuisson d'un atlas de 4096 px prenait 13,6 min sur le processeur,
# 05/12/2026), le processeur sinon ou si elle échoue en cours de cuisson : l'appareil employé est dit au journal.
sc.cycles.device = "CPU"
if appareil != "CPU":
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for genre in ("OPTIX", "CUDA"):
            try:
                prefs.compute_device_type = genre
            except TypeError:
                continue
            prefs.get_devices()
            cartes = [d for d in prefs.devices if d.type == genre]
            if cartes:
                for d in prefs.devices:
                    d.use = d.type == genre
                sc.cycles.device = "GPU"
                dire(appareil=genre, cartes=[d.name for d in cartes])
                break
    except Exception as exc:
        dire(appareil="CPU", motif="carte indisponible : %r" % (exc,))
sc.cycles.samples = 1
sc.render.bake.use_selected_to_active = True
sc.render.bake.use_cage = False
sc.render.bake.cage_extrusion = cage_rel * diag
sc.render.bake.max_ray_distance = portee_rel * diag
sc.render.bake.margin = 12

def emission_de(m, entree):
    """Remplace la sortie du matériau d'origine par une émission qui vaut le canal `entree` du Principled."""
    nt = m.node_tree; b = bsdf_de(m)
    sortie = next(nd for nd in nt.nodes if nd.type == "OUTPUT_MATERIAL")
    em = nt.nodes.get("_aurora_em") or nt.nodes.new("ShaderNodeEmission"); em.name = "_aurora_em"
    em.inputs["Strength"].default_value = 1.0
    for l in list(em.inputs["Color"].links):
        nt.links.remove(l)
    sock = b.inputs[entree]
    if sock.is_linked:
        nt.links.new(sock.links[0].from_socket, em.inputs["Color"])
    else:
        v = sock.default_value
        em.inputs["Color"].default_value = (tuple(v)[:3] + (1.0,)) if hasattr(v, "__len__") else (v, v, v, 1.0)
    for l in list(sortie.inputs["Surface"].links):
        nt.links.remove(l)
    nt.links.new(em.outputs["Emission"], sortie.inputs["Surface"])

def cuire(nom, entree, couleur):
    img = bpy.data.images.new("aurora_" + nom, width=res, height=res, alpha=False, float_buffer=False)
    img.colorspace_settings.name = "sRGB" if couleur else "Non-Color"
    noeud = nt_c.nodes.new("ShaderNodeTexImage"); noeud.image = img
    for nd in nt_c.nodes:
        nd.select = False
    noeud.select = True; nt_c.nodes.active = noeud
    for m in mats_s:
        emission_de(m, entree)
    bpy.ops.object.select_all(action="DESELECT")
    for s in sources:
        s.select_set(True)
    cible.select_set(True); bpy.context.view_layer.objects.active = cible
    try:
        bpy.ops.object.bake(type="EMIT")
    except RuntimeError as exc:
        if sc.cycles.device != "GPU":
            raise
        dire(appareil="CPU", motif="cuisson sur la carte en échec : %s" % str(exc)[:200])
        sc.cycles.device = "CPU"
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = "NONE"
        bpy.ops.object.bake(type="EMIT")
    dire(canal=nom, entree=entree, appareil=sc.cycles.device)
    return img, noeud

img_b, n_b = cuire("couleur", "Base Color", True)
nt_c.links.new(n_b.outputs["Color"], bsdf_c.inputs["Base Color"])
img_r, n_r = cuire("rugosite", "Roughness", False)
img_m, n_m = cuire("metal", "Metallic", False)
# Métal-rugosité assemblé comme glTF le lit : G = rugosité, B = métal.
px_r = np.empty(res * res * 4, dtype=np.float32); img_r.pixels.foreach_get(px_r)
px_m = np.empty(res * res * 4, dtype=np.float32); img_m.pixels.foreach_get(px_m)
mr = np.ones(res * res * 4, dtype=np.float32).reshape(-1, 4)
mr[:, 0] = 0.0; mr[:, 1] = px_r.reshape(-1, 4)[:, 0]; mr[:, 2] = px_m.reshape(-1, 4)[:, 0]
img_mr = bpy.data.images.new("aurora_metal_rugosite", width=res, height=res, alpha=False)
img_mr.colorspace_settings.name = "Non-Color"
img_mr.pixels.foreach_set(mr.reshape(-1))
for nd in (n_r, n_m):
    nt_c.nodes.remove(nd)
bpy.data.images.remove(img_r); bpy.data.images.remove(img_m)
n_mr = nt_c.nodes.new("ShaderNodeTexImage"); n_mr.image = img_mr
sep = nt_c.nodes.new("ShaderNodeSeparateColor")
nt_c.links.new(n_mr.outputs["Color"], sep.inputs["Color"])
nt_c.links.new(sep.outputs["Green"], bsdf_c.inputs["Roughness"])
nt_c.links.new(sep.outputs["Blue"], bsdf_c.inputs["Metallic"])
if not opaque:
    img_a, n_a = cuire("alpha", "Alpha", False)
    nt_c.links.new(n_a.outputs["Color"], bsdf_c.inputs["Alpha"])
    if hasattr(mat_c, "blend_method"):
        mat_c.blend_method = "CLIP" if mode_alpha == "MASK" else "BLEND"
if emet:
    img_e, n_e = cuire("emission", "Emission Color", True)
    nt_c.links.new(n_e.outputs["Color"], bsdf_c.inputs["Emission Color"])
    bsdf_c.inputs["Emission Strength"].default_value = b0.inputs["Emission Strength"].default_value
for entree in ("IOR", "Specular IOR Level"):
    if entree in b0.inputs and entree in bsdf_c.inputs and not b0.inputs[entree].is_linked:
        bsdf_c.inputs[entree].default_value = b0.inputs[entree].default_value
mat_c.use_backface_culling = mats_s[0].use_backface_culling
for img in bpy.data.images:
    if img.name.startswith("aurora_"):
        img.pack()

dire(etape="assemblage_et_emballage")
bpy.ops.object.select_all(action="DESELECT")
cible.select_set(True); bpy.context.view_layer.objects.active = cible
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", use_selection=True, export_yup=True,
                          export_normals=True, export_tangents=False)
dire(etape="export_glb")
journal["opaque"] = opaque; journal["emission"] = emet; journal["ok"] = True
json.dump(journal, open(journal_path, "w"))
print("TRANSFERT_OK", flush=True)
'''


def _mode_alpha(source: str | Path) -> str:
    """`alphaMode` du glTF d'origine : le premier mode non opaque de ses matériaux, OPAQUE s'ils le sont tous."""
    import pygltflib

    modes = [m.alphaMode or "OPAQUE" for m in (pygltflib.GLTF2().load(str(source)).materials or [])]
    return next((m for m in modes if m != "OPAQUE"), "OPAQUE")


def transferer(source: str | Path, cible: str | Path, sortie: str | Path, *, resolution: int | None = None,
               delai_s: int = 5400) -> dict[str, Any]:
    """Porte le matériau de `source` (texturé) sur la surface `cible` (géométrie), écrit `sortie`. Rend le
    journal : `ok`, canaux cuits, et le motif d'un échec (jamais avalé)."""
    from blender_locator import find_blender

    blender = find_blender() or os.environ.get("AURORA_BLENDER") or "blender"
    res = int(resolution or RESOLUTION)
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "transfert.py"
        script.write_text(BLENDER_SCRIPT, encoding="utf-8")
        # Journal à côté de la sortie, pas dans le dossier temporaire : tenu à jour étape par étape, il reste lisible
        # quand le noyau tue Blender (ou toute la porte) en pleine cuisson.
        journal = Path(sortie).with_name(Path(sortie).stem + ".transfert.json")
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.unlink(missing_ok=True)
        try:
            p = subprocess.run([blender, "--background", "--factory-startup", "--python", str(script), "--",
                                str(source), str(cible), str(sortie), str(res), str(CAGE), str(PORTEE),
                                sys.executable, str(journal), _mode_alpha(source),
                                os.environ.get("AURORA_TRANSFERT_APPAREIL", "auto").upper(),
                                str(Path(__file__).resolve().parent)],
                               capture_output=True, text=True, timeout=delai_s)
        except subprocess.TimeoutExpired:
            return {"schema": SCHEMA, "ok": False, "motif": "délai de %d s dépassé" % delai_s}
        rapport = json.loads(journal.read_text(encoding="utf-8")) if journal.is_file() else {}
    ok = bool(rapport.get("ok")) and "TRANSFERT_OK" in (p.stdout or "") and Path(sortie).is_file()
    rapport.update({"schema": SCHEMA, "ok": ok, "resolution": res, "cage_relative": CAGE, "portee_relative": PORTEE})
    if not ok:
        rapport["motif"] = (p.stderr or p.stdout or "")[-600:]
    return rapport


def main(arguments: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("source")
    ap.add_argument("cible")
    ap.add_argument("sortie")
    ap.add_argument("--resolution", type=int, default=None)
    a = ap.parse_args(arguments)
    r = transferer(a.source, a.cible, a.sortie, resolution=a.resolution)
    print(json.dumps(r, ensure_ascii=False, default=str))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
