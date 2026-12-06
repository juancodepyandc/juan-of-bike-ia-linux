"""Rendu studio photoréaliste d'un GLB d'assemblage avec Blender Cycles (lancé hors du processus principal).

Utilisation :
    blender -b --factory-startup -P rendu_studio_blender.py -- requete.json
    python_avec_bpy rendu_studio_blender.py requete.json

`requete.json` : {"glb": chemin, "vues": [{"sortie": png, "direction": [x, y, z] (repère glTF, Y haut),
"temps_s": float | null, "eclate": bool}], "resolution": [l, h], "echantillons": int}

Plateau photo : sol infini blanc cassé qui reçoit les ombres (courbe de raccord invisible), trois sources
surfaciques (principale chaude, débouchage froid, contre-jour qui découpe la silhouette), ciel de studio en dégradé
pour les reflets des métaux, cadrage serré sur les sommets réels, profondeur de champ légère, débruitage
OpenImageDenoise, transformée de vue AgX. Aucun réglage propre à un objet : tout dépend de la taille de la scène.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy  # type: ignore
from mathutils import Vector  # type: ignore


def _vider() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _bornes(objets) -> tuple[Vector, Vector]:
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for o in objets:
        if o.type != "MESH":
            continue
        for c in o.bound_box:
            w = o.matrix_world @ Vector(c)
            lo = Vector((min(lo[i], w[i]) for i in range(3)))
            hi = Vector((max(hi[i], w[i]) for i in range(3)))
    return lo, hi


def _points(objets, maxi: int = 60000) -> list[Vector]:
    """Sommets (repère monde) de la scène, sous-échantillonnés : base du cadrage serré."""
    pts: list[Vector] = []
    total = sum(len(o.data.vertices) for o in objets if o.type == "MESH") or 1
    pas = max(1, total // maxi)
    for o in objets:
        if o.type != "MESH":
            continue
        n = len(o.data.vertices)
        co = [0.0] * (3 * n)
        o.data.vertices.foreach_get("co", co)
        mw = o.matrix_world
        for i in range(0, n, pas):
            pts.append(mw @ Vector(co[3 * i:3 * i + 3]))
    return pts


def _cadrer(pts: list[Vector], cible: Vector, d: Vector, tx: float, ty: float, marge: float = 0.08):
    """Recul et cible pour que TOUS les points tiennent dans le champ (marge relative), objet centré à l'image.
    Remplace la sphère englobante, trop lâche pour un objet plat (drone, voiture) vu de trois quarts."""
    haut = Vector((0.0, 0.0, 1.0))
    droite = (-d).cross(haut)
    if droite.length < 1e-6:
        droite = Vector((1.0, 0.0, 0.0))
    droite.normalize()
    dessus = droite.cross(-d).normalized()
    tx, ty = tx * (1.0 - marge), ty * (1.0 - marge)
    recul = 1.0
    for _ in range(4):
        rel = [(p - cible) for p in pts]
        recul = max(max(r.dot(d) + abs(r.dot(droite)) / tx, r.dot(d) + abs(r.dot(dessus)) / ty) for r in rel)
        ax = [r.dot(droite) / max(recul - r.dot(d), 1e-9) for r in rel]
        ay = [r.dot(dessus) / max(recul - r.dot(d), 1e-9) for r in rel]
        dx, dy = 0.5 * (max(ax) + min(ax)), 0.5 * (max(ay) + min(ay))
        if abs(dx) < 0.002 and abs(dy) < 0.002:
            break
        cible = cible + droite * (dx * recul) + dessus * (dy * recul)
    return recul, cible


def _monde(scene, hdri: str | None = None, intensite: float = 0.8) -> None:
    """Fond de studio en dégradé vu par la caméra. Avec une carte d'environnement HDR (photo de studio réelle, CC0),
    c'est elle qui éclaire et se reflète dans les métaux et la coque ; la caméra voit toujours le dégradé neutre."""
    _monde_degrade(scene)
    if not hdri or not Path(hdri).is_file():
        return
    nt = scene.world.node_tree
    fond = next(n for n in nt.nodes if n.type == "BACKGROUND")
    sortie = next(n for n in nt.nodes if n.type == "OUTPUT_WORLD")
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.image = bpy.data.images.load(str(hdri), check_existing=True)
    eclairage = nt.nodes.new("ShaderNodeBackground")
    eclairage.inputs["Strength"].default_value = float(intensite)
    nt.links.new(env.outputs["Color"], eclairage.inputs["Color"])
    chemin = nt.nodes.new("ShaderNodeLightPath")
    melange = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(chemin.outputs["Is Camera Ray"], melange.inputs["Fac"])
    nt.links.new(eclairage.outputs["Background"], melange.inputs[1])
    nt.links.new(fond.outputs["Background"], melange.inputs[2])
    nt.links.new(melange.outputs["Shader"], sortie.inputs["Surface"])


def _monde_degrade(scene) -> None:
    monde = bpy.data.worlds.new("studio")
    scene.world = monde
    monde.use_nodes = True
    nt = monde.node_tree
    nt.nodes.clear()
    coord = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    rampe = nt.nodes.new("ShaderNodeValToRGB")
    fond = nt.nodes.new("ShaderNodeBackground")
    sortie = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(coord.outputs["Generated"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], rampe.inputs["Fac"])
    rampe.color_ramp.elements[0].position = 0.45
    rampe.color_ramp.elements[0].color = (0.32, 0.33, 0.35, 1.0)
    rampe.color_ramp.elements[1].position = 0.85
    rampe.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    nt.links.new(rampe.outputs["Color"], fond.inputs["Color"])
    fond.inputs["Strength"].default_value = 0.55
    nt.links.new(fond.outputs["Background"], sortie.inputs["Surface"])


def _lumiere(nom: str, position: Vector, cible: Vector, taille: float, puissance: float, couleur) -> None:
    donnees = bpy.data.lights.new(nom, "AREA")
    donnees.shape = "RECTANGLE"
    donnees.size = taille
    donnees.size_y = taille * 0.6
    donnees.energy = puissance
    donnees.color = couleur
    obj = bpy.data.objects.new(nom, donnees)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = position
    obj.rotation_euler = (cible - position).to_track_quat("-Z", "Y").to_euler()


def _sol(z: float, taille: float) -> None:
    """Sol de studio : plan large raccordé en courbe vers le fond, matière mate claire qui garde les ombres."""
    bpy.ops.mesh.primitive_plane_add(size=taille, location=(0.0, 0.0, z))
    sol = bpy.context.active_object
    sol.name = "sol_studio"
    mat = bpy.data.materials.new("sol")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.80, 0.81, 0.83, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.62
    sol.data.materials.append(mat)


def _temps_vers_image(scene, temps_s: float | None) -> None:
    if temps_s is None:
        return
    fps = scene.render.fps / scene.render.fps_base
    scene.frame_set(int(round(temps_s * fps)) + 1)


def rendre(requete: dict) -> list[str]:
    sorties = []
    for vue in requete["vues"]:
        _vider()
        scene = bpy.context.scene
        bpy.ops.import_scene.gltf(filepath=str(vue.get("glb") or requete["glb"]))
        _temps_vers_image(scene, vue.get("temps_s"))
        bpy.context.view_layer.update()
        objets = [o for o in scene.objects if o.type == "MESH"]
        lo, hi = _bornes(objets)
        centre = (lo + hi) / 2.0
        taille = max((hi - lo).length, 1e-3)
        # Blender importe le glTF en Z haut : la direction de vue glTF (x, y, z) devient (x, -z, y)
        dx, dy, dz = vue["direction"]
        d = Vector((dx, -dz, dy)).normalized()
        _monde(scene, requete.get("hdri"), float(requete.get("intensite_hdri", 0.8)))
        if d.z > -0.05:                      # vue de dessous : pas de sol entre la caméra et l'objet
            _sol(lo.z - 0.0005 * taille, 40.0 * taille)
        cible = centre
        # sources placées autour de la scène, à l'échelle de sa taille (puissance en W ∝ surface éclairée)
        haut = Vector((0.0, 0.0, 1.0))
        cote = d.cross(haut).normalized() if abs(d.dot(haut)) < 0.99 else Vector((1.0, 0.0, 0.0))
        p = taille * taille
        _lumiere("principale", cible - 1.6 * taille * d + 1.3 * taille * cote + 1.6 * taille * haut, cible,
                 1.1 * taille, 260.0 * p, (1.0, 0.96, 0.90))
        _lumiere("debouchage", cible - 1.6 * taille * d - 1.8 * taille * cote + 0.7 * taille * haut, cible,
                 1.6 * taille, 90.0 * p, (0.90, 0.95, 1.0))
        _lumiere("contre_jour", cible + 1.8 * taille * d + 1.4 * taille * haut, cible,
                 1.0 * taille, 220.0 * p, (1.0, 1.0, 1.0))
        # caméra : focale 70 mm (perspective de produit), recul calculé pour que la sphère englobante tienne
        cam_d = bpy.data.cameras.new("camera")
        cam_d.lens = 70.0
        cam_d.sensor_width = 36.0
        cam = bpy.data.objects.new("camera", cam_d)
        scene.collection.objects.link(cam)
        res = requete.get("resolution", [1600, 1200])
        # cadrage serré sur les sommets réels (marge de 8 % du champ de chaque côté)
        tx = 0.5 * 36.0 / 70.0
        ty = tx * res[1] / res[0]
        recul, vise = _cadrer(_points(objets), centre, d, tx, ty)
        cam.location = vise + d * recul
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        cam_d.clip_start = recul * 0.01
        cam_d.clip_end = recul * 100.0
        cam_d.dof.use_dof = True
        cam_d.dof.focus_distance = recul
        cam_d.dof.aperture_fstop = 32.0          # produit net de bout en bout, à peine de flou au loin
        scene.camera = cam
        # moteur
        scene.render.engine = "CYCLES"
        scene.cycles.device = "GPU" if requete.get("gpu") and _activer_gpu() else "CPU"
        scene.cycles.samples = int(requete.get("echantillons", 160))
        scene.cycles.use_denoising = True
        scene.cycles.max_bounces = 8
        scene.render.resolution_x, scene.render.resolution_y = res
        scene.render.film_transparent = False
        try:
            scene.view_settings.view_transform = "AgX"
            scene.view_settings.look = "AgX - Medium High Contrast"
        except TypeError:
            pass
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = str(vue["sortie"])
        bpy.ops.render.render(write_still=True)
        sorties.append(str(vue["sortie"]))
    return sorties


def _activer_gpu() -> bool:
    """Active les cartes pour Cycles (OptiX, sinon CUDA, HIP, oneAPI, Metal). Sans cela, `device = "GPU"` retombe
    silencieusement sur le processeur avec les préférences d'usine. Faux si aucune carte n'est utilisable."""
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
    except (KeyError, AttributeError):
        return False
    for genre in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
        try:
            prefs.compute_device_type = genre
        except TypeError:
            continue
        prefs.get_devices()
        cartes = [d for d in prefs.devices if d.type == genre]
        if cartes:
            for d in prefs.devices:
                d.use = d.type == genre
            print(json.dumps({"cycles_cartes": genre, "noms": [d.name for d in cartes]}), flush=True)
            return True
    return False


def main() -> None:
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    requete = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    print(json.dumps({"rendus": rendre(requete)}))


if __name__ == "__main__":
    main()
