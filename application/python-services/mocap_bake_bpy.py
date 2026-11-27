"""mocap_bake_bpy — transfert d'un BVH sur le squelette d'un personnage, dans Blender.

Tourne DANS Blender. L'appelant (le script embarqué de rigify_autorig.py, ou mia_mocap_retarget.py pour un
squelette Make-It-Animatable) a importé le maillage riggé et fournit l'armature, les maillages et le sol.

Le module externe ``retarget_bvh`` (Thomas Larsson, ``~/.local/share/auroraia/external/retarget_bvh``) lit le BVH,
reconnaît les deux squelettes et apparie leurs os ; la LOI du transfert est posée depuis ce module, au moment de
l'exécution, sans toucher au code externe (transfert_mouvement.py la décrit et la mesure) :
  * pose de correspondance de la cible par la rotation minimale qui amène chaque os sur la direction de l'os
    source au repos (aucune torsion ajoutée à la liaison) — elle remplace la « pose en T automatique » du module
    externe, qui imposait un roulis canonique puis annulait une composante d'Euler : 150 à 170° de torsion
    constante sur les bras d'un squelette lié en A (banc du 21/11/2026) ;
  * aucune clé de mise en pose : le clip commence à la première image du BVH (le module externe gardait une
    image de pose en T en tête du clip) ;
  * le clip joue à la cadence du BVH (20 images/s pour le générateur texte→mouvement, posé avant image pour
    image sur 30 : ×1,5 trop vite) et porte le nom que l'appelant donne, à défaut celui du fichier source.

Retouches : celles qui éloignaient le mouvement livré du mouvement source sans raison physique mesurée
(amplification ×1,6 des bras du BVH, ×1,35 des bras FK, serrage de la colonne, limites du cou, borne locale du
pied IK, doigts courbés) sont archivées dans archives/mouvement_transfert_20261121/. L'option « genoux et coudes
positifs » du module externe est coupée : elle forçait la composante x du quaternion des avant-bras et des
jambes à ne jamais passer sous sa valeur de la première image, une règle de repère, pas une limite articulaire ;
ce qu'elle aurait fait est mesuré et rapporté (``retouches_ecartees``). Restent : la mise à zéro de la translation
racine sur un rig Rigify (voie Rigify, non mesurée ici) et le relèvement d'un pied IK sous le sol (pénétration
mesurée image par image).

Entrée publique : ``run_mocap_bake(rig, bvh_path, orig_mesh_names, ground_z, mesh_fallback, ...)``.
"""
from __future__ import annotations

import math
import os
import sys
import types

# bpy is only importable inside a running Blender. Import lazily so the file
# still passes `python -m py_compile`.
if "bpy" in sys.modules or os.environ.get("AURORA_INSIDE_BLENDER"):
    import bpy  # type: ignore
    import mathutils  # type: ignore
else:  # pragma: no cover - typechecking convenience
    bpy = None  # type: ignore
    mathutils = None  # type: ignore


DEFAULT_RETARGET_HOME = os.path.expanduser("~/.local/share/auroraia/external")


def _register_retarget_bvh() -> str:
    """Make sure the retarget_bvh addon is registered.

    Returns the path to the addon root. Raises RuntimeError on failure.
    """
    ext_root = os.environ.get("AURORA_RETARGET_BVH_EXT_ROOT") or DEFAULT_RETARGET_HOME
    if ext_root not in sys.path:
        sys.path.insert(0, ext_root)
    # Import the addon package as a regular module tree
    import importlib
    try:
        pkg = importlib.import_module("retarget_bvh")
    except Exception as exc:  # pragma: no cover - env misconfig
        raise RuntimeError(
            f"retarget_bvh addon not importable from {ext_root}: {exc}"
        ) from exc

    # register submodules — the addon expects manual registration when we skip
    # bpy.ops.preferences.addon_enable (blender_manifest.toml is 5.1+ only).
    try:
        pkg.register()
    except Exception as exc:
        # tolerate "already registered"
        if "already" not in str(exc).lower():
            raise RuntimeError(f"retarget_bvh register() failed: {exc}") from exc

    # Force BS() to a sane default. When registration goes through the addon
    # preferences UI, prefs is filled by Blender; in manual/headless mode it
    # stays None and any BS().foo access throws.
    from retarget_bvh.bsettings import BD  # type: ignore

    if BD.prefs is None:
        BD.prefs = types.SimpleNamespace(
            verbose=False,
            useLimits=False,
            useUnlock=False,
            ignoreLeafBones=False,
            useBlenderBvh=True,
            useNativeFbx=False,
        )
    return os.path.join(ext_root, "retarget_bvh")


def _select_rig(rig):
    """Deselect all + select rig + make active, tolerating any starting mode.

    retarget_bvh leaves us in POSE mode with a non-rig active object in some
    cases; ``bpy.ops.object.select_all`` then throws ``context is incorrect``.
    We bypass ops and drive selection through direct attribute writes.
    """
    # First force OBJECT mode via a temp_override tied to the rig itself so
    # mode_set doesn't require an already-good context.
    try:
        with bpy.context.temp_override(
            active_object=rig, object=rig, selected_objects=[rig]
        ):
            if bpy.context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        pass
    # Now scan every selectable object in the view layer and clear selection.
    for o in list(bpy.context.view_layer.objects):
        try:
            if o.select_get():
                o.select_set(False)
        except Exception:
            pass
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig


def _to_object_mode(rig=None):
    """Force OBJECT mode; works even when the current context is broken."""
    if bpy.context.mode == "OBJECT":
        return
    if rig is not None:
        try:
            with bpy.context.temp_override(
                active_object=rig, object=rig, selected_objects=[rig]
            ):
                bpy.ops.object.mode_set(mode="OBJECT")
                return
        except Exception:
            pass
    try:
        bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        pass


def _to_pose_mode(rig):
    _select_rig(rig)
    if bpy.context.mode != "POSE":
        try:
            with bpy.context.temp_override(
                active_object=rig, object=rig, selected_objects=[rig]
            ):
                bpy.ops.object.mode_set(mode="POSE")
        except Exception:
            bpy.ops.object.mode_set(mode="POSE")


def sanitize_bvh_root(src: str, dst: str, lock_yaw: bool = True) -> None:
    """Zero out ROOT translation channels (and optionally yaw drift).

    Retarget_bvh maps the source Hips translation onto Rigify's ``torso``
    control, and the accumulated 4-5 m of world walk drags the upper-body
    controls with it — spine/head/arms end up stretched by the same offset
    while the pose (rotations) walks correctly. Zeroing the translation
    turns the clip into a WALK-IN-PLACE cycle: the arms still swing, the
    legs still stride, the pelvis still bobs, but there's no global drift.
    That's the industry-standard shape for a rig walk cycle and it renders
    identically under a camera framed on the character.

    ``lock_yaw`` additionally DETRENDS the ROOT Y-rotation channel (yaw): we
    subtract the linear trend so the character's average heading stays
    constant across the clip. The MoMask training set contains gentle
    heading changes; without detrending the previewed character slowly
    turns from side view into back view over 8 seconds, which reads as
    "rotating in place" instead of "walking forward". Local pelvis yaw
    wobble (the natural 5° oscillation each stride) is preserved.

    Confirmed 2026-07-13: with translation kept, frame 100 of ``repeat2``
    exploded the shirt/head; with translation zeroed, the same clip renders
    cleanly with a visible arm swing (see /tmp/auroraia/mocap_test/frames_v7_zerot).
    """
    lines = open(src, "r", encoding="utf-8", errors="replace").read().splitlines()
    # First, extract the sequence of root Y-rotations so we can compute the
    # linear trend to subtract. BVH root channel order is per the header —
    # standard SMPL export uses ``Xpos Ypos Zpos Zrot Yrot Xrot``.
    motion = False
    root_yrots: list[float] = []
    frame_indices: list[int] = []
    for i, ln in enumerate(lines):
        if ln.strip() == "MOTION":
            motion = True
            continue
        if not motion:
            continue
        s = ln.strip()
        if s.startswith("Frames:") or s.startswith("Frame Time:") or s == "":
            continue
        toks = ln.split()
        if len(toks) >= 6:
            try:
                root_yrots.append(float(toks[4]))
                frame_indices.append(i)
            except ValueError:
                pass

    yaw_slope = 0.0
    yaw_intercept = 0.0
    if lock_yaw and len(root_yrots) > 8:
        import numpy as _np

        y = _np.array(root_yrots, dtype=_np.float64)
        # Unwrap so a jump from +179 -> -179 doesn't fake a huge trend.
        y = _np.unwrap(y * _np.pi / 180.0) * 180.0 / _np.pi
        x = _np.arange(len(y))
        # linear fit y = slope*x + intercept
        A = _np.vstack([x, _np.ones_like(x)]).T
        yaw_slope, yaw_intercept = _np.linalg.lstsq(A, y, rcond=None)[0]

    # Now rewrite the file
    out = []
    motion = False
    kframe = 0
    for ln in lines:
        if not motion:
            out.append(ln)
            if ln.strip() == "MOTION":
                motion = True
            continue
        s = ln.strip()
        if s.startswith("Frames:") or s.startswith("Frame Time:") or s == "":
            out.append(ln)
            continue
        toks = ln.split()
        if len(toks) >= 6:
            toks[0] = "0.0"
            toks[1] = "0.0"
            toks[2] = "0.0"
            if lock_yaw and root_yrots:
                # subtract the linear trend from root Y-rotation
                try:
                    raw = float(toks[4])
                    corrected = raw - (yaw_slope * kframe)  # trend only
                    toks[4] = "%.6f" % corrected
                except ValueError:
                    pass
            kframe += 1
        out.append("\t".join(toks))
    with open(dst, "w", encoding="utf-8") as f:
        f.write("\n".join(out))


def _iter_action_fcurves(action):
    """Blender 4.4 & 5.x action layered-slots compatibility."""
    # Legacy (< 4.4): action.fcurves works.
    fcs = getattr(action, "fcurves", None)
    if fcs and len(fcs):
        return list(fcs)
    # Layered (5.x): traverse channelbags
    out = []
    for layer in getattr(action, "layers", []) or []:
        for strip in getattr(layer, "strips", []) or []:
            for cb in getattr(strip, "channelbags", []) or []:
                for fc in getattr(cb, "fcurves", []) or []:
                    out.append(fc)
    return out


def _np3(m) -> "np.ndarray":
    """Partie rotation (orthonormée) d'une matrice mathutils, en numpy."""
    import numpy as np
    import transfert_mouvement as tm

    return tm.orthonormer(np.array([[m[i][j] for j in range(3)] for i in range(3)], dtype=np.float64))


def _installer_loi_de_correspondance(rapport: dict):
    """Pose la loi du transfert dans le module externe, le temps d'un appel ; rend la fonction qui le rétablit.

    - ``retarget.CAnimation.putInTPoses`` : la pose de correspondance (transfert_mouvement.correspondance) est
      calculée sur les têtes d'os au repos de la source (le BVH à rotations nulles) et à la liaison de la cible,
      dans le monde ; la matrice de passage de chaque paire d'os vaut repos_source⁻¹ · correspondance_cible, si
      bien que l'addon écrit W_cible(t) = W_source(t) · W_source(repos)⁻¹ · S · W_cible(liaison).
    - ``t_pose.setKeys`` : aucune mise en pose (source ou cible) ne devient une clé du clip.
    """
    import numpy as np
    import mathutils as _mu
    import transfert_mouvement as tm
    from retarget_bvh import retarget as _rt  # type: ignore
    from retarget_bvh import t_pose as _tp  # type: ignore

    ancien_put = _rt.CAnimation.putInTPoses
    ancien_cles = _tp.setKeys
    rapport.setdefault("cles_de_mise_en_pose_evitees", 0)

    def sans_cle(pb):  # noqa: ARG001 - signature du module externe
        rapport["cles_de_mise_en_pose_evitees"] += 1

    def put_in_t_poses(self, context):
        bpy.context.view_layer.update()
        anims = list(self.boneAnims.values())
        rang = {id(b): k for k, b in enumerate(anims)}
        parents = [rang.get(id(b.parent), -1) if b.parent is not None else -1 for b in anims]
        ms, mt = _np3(self.srcRig.matrix_world), _np3(self.trgRig.matrix_world)
        # La formule de l'addon (trg = src(t) · A) compose les deux espaces d'armature : elle n'est juste que si
        # les deux armatures ont la même orientation dans le monde. Sinon l'étape le dit et s'arrête.
        ecart = float(np.degrees(tm.angle_de_rotation(ms.T @ mt)))
        rapport["ecart_des_reperes_d_armature_deg"] = round(ecart, 4)
        if ecart > 1e-3:
            raise RuntimeError("armatures source et cible d'orientations différentes (%.3f°) : transfert non "
                               "défini par la formule du module externe" % ecart)

        def tete(pb, m):
            return m @ np.array(pb.bone.head_local, dtype=np.float64)

        dirs_c = [[tete(c.trgBone, mt) - tete(b.trgBone, mt) for c in anims if c.parent is b] for b in anims]
        dirs_s = [[tete(c.srcBone, ms) - tete(b.srcBone, ms) for c in anims if c.parent is b] for b in anims]
        s, regles = tm.correspondance(parents, dirs_c, dirs_s)
        for k, b in enumerate(anims):
            sa = mt.T @ s[k] @ mt
            r_t = _np3(b.trgBone.bone.matrix_local)
            r_s = _np3(b.srcBone.bone.matrix_local)
            b.aMatrix = _mu.Matrix((r_s.T @ (sa @ r_t)).tolist()).to_4x4()
        rapport["loi"] = "correspondance_minimale_repere_rigide"
        rapport["os"] = {b.trgBone.name: {"source": b.srcBone.name, "regle": regles[k],
                                          "rotation_deg": round(float(np.degrees(tm.angle_de_rotation(s[k]))), 3)}
                         for k, b in enumerate(anims)}

    _rt.CAnimation.putInTPoses = put_in_t_poses
    _tp.setKeys = sans_cle

    def retablir():
        _rt.CAnimation.putInTPoses = ancien_put
        _tp.setKeys = ancien_cles

    return retablir


def _load_and_retarget(rig, bvh_path: str, use_nla: bool = False,
                       target_rig: str = "", rapport: dict | None = None) -> None:
    """mcp.load_and_retarget sous la loi de correspondance (voir _installer_loi_de_correspondance)."""
    from retarget_bvh.bsettings import mcpRna  # type: ignore

    rapport = {} if rapport is None else rapport
    scn = bpy.context.scene
    mcpRna(scn).SourceRig = "Automatic"
    mcpRna(scn).TargetRig = "Automatic"
    mcpRna(scn).SourceTPose = "Default"
    mcpRna(scn).TargetTPose = "Default"

    _to_object_mode()
    _select_rig(rig)

    # useBendPositive=False : voir la docstring du module (règle de repère, pas une limite articulaire).
    kwargs = {"filepath": bvh_path, "useNLA": use_nla, "useBendPositive": False}
    if target_rig:
        # Squelette cible CONNU de l'addon (known_rigs/*.json): la devinette
        # automatique se perd sur les rigs Mixamo sans doigts (MIA) — «Top of
        # spine LeftToeBase has 0 children» — alors que la table Mixamo mappe
        # exactement ces os. useAutoTarget=False sinon la devinette re-ecrase
        # le choix.
        try:
            from retarget_bvh.bsettings import BD as _BD  # type: ignore
            _BD.ensureTargetInited(scn)
            mcpRna(scn).TargetRig = target_rig
            kwargs["useAutoTarget"] = False
            print("MOCAP_INFO: cible forcee '%s' (auto-detect coupe)" % target_rig)
        except Exception as _te:  # noqa: BLE001
            print("MOCAP_INFO: cible forcee '%s' indisponible (%r) -> auto"
                  % (target_rig, _te))
            mcpRna(scn).TargetRig = "Automatic"

    retablir = _installer_loi_de_correspondance(rapport)
    try:
        # retarget_bvh raises MocapMessage("...retargeted") as a soft signal on
        # success in older builds; wrap so the caller doesn't crash on it.
        bpy.ops.mcp.load_and_retarget(**kwargs)
    except RuntimeError as exc:
        # Diffeomorphic uses raise MocapMessage on success in some versions —
        # the message contains "retargeted" or "BVH file(s) retargeted".
        msg = str(exc).lower()
        if "retargeted" in msg or "mocap" in msg:
            pass
        else:
            raise
    finally:
        retablir()
    if rapport.get("loi") is None:
        # La loi n'a pas été appelée : l'addon a pris un autre chemin que CAnimation, le transfert n'est pas défini.
        raise RuntimeError("loi de correspondance jamais appliquée par le module externe : transfert non défini")
    # Piege verifie: sur echec d'auto-detection l'addon imprime «*** BVH
    # Retargeter Error ***» et TERMINE sans lever — l'echec passait pour un
    # succes et on cuisait 1 frame de pose de repos (statue livree). Le
    # retarget doit avoir depose une action couvrant plusieurs frames.
    act = rig.animation_data.action if rig.animation_data else None
    xs = [kp.co.x for fc in (_iter_action_fcurves(act) if act else []) for kp in fc.keyframe_points]
    span = (max(xs) - min(xs)) if xs else 0.0
    if span < 2.0:
        raise RuntimeError(
            "retarget sans effet (action=%s, portee=%.1f frame(s)) — echec "
            "silencieux de l'addon" % (act.name if act else "aucune", span))


def _retirer_cles_hors_source(rig, premiere: int, derniere: int) -> int:
    """Retire toute clé hors des images du BVH (le clip commence à la première image du mouvement source)."""
    act = rig.animation_data.action if rig.animation_data else None
    retirees = 0
    for fc in (_iter_action_fcurves(act) if act else []):
        # Une clé retirée réalloue la collection : chaque retrait relit les clés restantes.
        while True:
            hors = [kp for kp in fc.keyframe_points if kp.co.x < premiere - 0.5 or kp.co.x > derniere + 0.5]
            if not hors:
                break
            fc.keyframe_points.remove(hors[0])
            retirees += 1
        fc.update()
    return retirees


def _poser_la_cadence_de_la_source(pas_s: float) -> dict:
    """Une image du BVH = une image de la scène (import sans mise à l'échelle) : la scène prend donc la cadence du
    BVH, et l'export en secondes rend la durée de la source."""
    scn = bpy.context.scene
    fps = max(1, int(round(1.0 / pas_s)))
    scn.render.fps = fps
    scn.render.fps_base = fps * pas_s
    return {"pas_s": pas_s, "fps": fps, "fps_base": scn.render.fps_base}


def _mesurer_retouches_ecartees(rig) -> dict:
    """Ce que les retouches retirées auraient fait sur CE clip, mesuré sur l'action transférée (rien n'est
    modifié) : rotation locale maximale de chaque os de la colonne, du cou et de la tête (le serrage archivé la
    bornait à 10–22°), et clés que « coudes et genoux positifs » aurait relevées (composante x du quaternion
    sous sa valeur de la première image)."""
    from retarget_bvh.bsettings import mcpRna  # type: ignore

    act = rig.animation_data.action if rig.animation_data else None
    if act is None:
        return {"mesurable": False, "motif": "aucune action"}
    par_chemin: dict[str, dict[int, object]] = {}
    for fc in _iter_action_fcurves(act):
        par_chemin.setdefault(fc.data_path, {})[fc.array_index] = fc
    colonne, plies = {}, {}
    for pb in rig.pose.bones:
        canon = str(getattr(mcpRna(pb), "Bone", "") or "")
        fcs = par_chemin.get(pb.path_from_id("rotation_quaternion"), {})
        if len(fcs) < 4:
            continue
        images = sorted({int(round(kp.co.x)) for kp in fcs[0].keyframe_points})
        if canon in ("spine", "spine-1", "chest", "neck", "head"):
            angles = []
            for f in images:
                q = mathutils.Quaternion([fcs[i].evaluate(f) for i in range(4)])
                q.normalize()
                angles.append(math.degrees(q.angle))
            colonne[pb.name] = {"rotation_locale_max_deg": round(max(angles), 2) if angles else None}
        if canon in ("forearm.L", "forearm.R", "shin.L", "shin.R"):
            y0 = fcs[1].keyframe_points[0].co.y if len(fcs[1].keyframe_points) else 0.0
            sous = [y0 - kp.co.y for kp in fcs[1].keyframe_points if kp.co.y < y0]
            plies[pb.name] = {"cles_qui_auraient_ete_relevees": len(sous),
                              "ecart_max_composante_x": round(max(sous), 4) if sous else 0.0,
                              "cles": len(fcs[1].keyframe_points)}
    return {"mesurable": True, "colonne": colonne, "coudes_genoux_positifs": plies}


def _foot_lock_per_frame(rig, ground_z: float, frame_start: int, frame_end: int) -> int:
    """Sink-proof foot lock across a walk clip.

    We iterate the action, and for each frame where a foot IK target would go
    below ``ground_z`` in world Z, we lift it back up and rekey. Runs after
    the LIMIT_LOCATION constraint so we know the local floor is 0.
    """
    _to_pose_mode(rig)
    corrections = 0
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for side in ("L", "R"):
        foot = rig.pose.bones.get(f"foot_ik.{side}") or rig.pose.bones.get(f"foot.{side}")
        if foot is None:
            continue
        for f in range(frame_start, frame_end + 1):
            bpy.context.scene.frame_set(f)
            depsgraph.update()
            world_head = rig.matrix_world @ foot.head
            if world_head.z < ground_z - 0.005:
                # lift in world; convert delta to local
                dz = (ground_z - world_head.z) + 0.002
                # nudge in local frame — foot_ik local Y is up-ish for Rigify
                foot.location.y += dz
                try:
                    foot.keyframe_insert(data_path="location", frame=f)
                    corrections += 1
                except Exception:
                    pass
    return corrections



def run_mocap_bake(
    rig,
    bvh_path: str,
    orig_mesh_names,
    ground_z: float,
    mesh_fallback=None,
    per_frame_foot_lock: bool = True,
    nom_du_clip: str = "",
) -> dict:
    """Transfère le BVH sur ``rig`` selon la loi de correspondance. Rend un rapport (étapes et mesures)."""
    import transfert_mouvement as tm

    bvh_origine = bvh_path
    report = {"bvh": bvh_path, "steps": {}}
    _register_retarget_bvh()
    try:
        _bvh = tm.lire_bvh(bvh_origine)
        images_source, pas_source = len(_bvh["mouvement"]), float(_bvh["pas_s"])
    except (OSError, ValueError) as exc:
        raise RuntimeError("BVH illisible : %s" % exc) from exc
    if images_source < 2 or not pas_source > 0:
        raise RuntimeError("BVH sans mouvement (%d image(s), pas %r)" % (images_source, pas_source))
    report["steps"]["cadence"] = _poser_la_cadence_de_la_source(pas_source)

    # Translation racine. Sur un rig RIGIFY, le canal Hips du BVH pilote le contrôle torso et un chemin de ~5 m
    # déchirait chemise et cheveux (13/07/2026) : la translation est mise à zéro (marche sur place) — voie Rigify,
    # non mesurée par l'instrument de fidélité. Sur un rig MIXAMO, Hips est la racine rigide : la translation
    # déplace le corps entier sans rien déchirer, et la retirer fait glisser le pied d'appui ; elle est gardée.
    _tmp_bvh_files: list[str] = []
    _is_mixamo = any("mixamo" in b.name.lower() for b in rig.data.bones)
    _keep_root = os.environ.get("AURORA_MOCAP_KEEP_ROOT_TRANS", "0") == "1" or _is_mixamo
    if _keep_root:
        report["steps"]["sanitize_bvh"] = "root_translation_KEPT (mixamo anti-skate)" if _is_mixamo else "root_translation_kept (env)"
    if not _keep_root:
        import tempfile as _tf
        with _tf.NamedTemporaryFile(suffix="_inplace.bvh", delete=False) as _tfh2:
            sanitized = _tfh2.name
        _tmp_bvh_files.append(sanitized)
        try:
            lock_yaw = os.environ.get("AURORA_MOCAP_LOCK_YAW", "1") != "0"
            sanitize_bvh_root(bvh_path, sanitized, lock_yaw=lock_yaw)
            bvh_path = sanitized
            report["steps"]["sanitize_bvh"] = (
                "root_translation_zeroed" + (",yaw_detrended" if lock_yaw else "")
            )
        except Exception as exc:
            report["steps"]["sanitize_bvh_error"] = str(exc)

    transfert: dict = {}
    try:
        _load_and_retarget(rig, bvh_path, use_nla=False,
                           target_rig="Mixamo" if _is_mixamo else "", rapport=transfert)
    finally:
        for _tmp_bvh in _tmp_bvh_files:
            try:
                os.unlink(_tmp_bvh)
            except OSError:
                pass
    report["steps"]["retarget"] = "ok"
    # Le BVH est importé à partir de l'image 1 : le clip couvre exactement les images 1..N de la source.
    transfert["cles_hors_source_retirees"] = _retirer_cles_hors_source(rig, 1, images_source)
    act = rig.animation_data.action
    act.name = tm.nom_du_clip(nom_du_clip, bvh_origine)
    transfert["nom_du_clip"] = act.name
    report["steps"]["transfert"] = transfert
    try:
        report["steps"]["retouches_ecartees"] = _mesurer_retouches_ecartees(rig)
    except Exception as exc:  # noqa: BLE001 - une mesure manquée est rapportée, le transfert reste valable
        report["steps"]["retouches_ecartees"] = {"mesurable": False, "motif": repr(exc)}

    scn = bpy.context.scene
    f0, f1 = 1, images_source
    scn.frame_start = f0
    scn.frame_end = f1
    report["frame_range"] = [f0, f1]

    # Pied IK sous le sol (voie Rigify) : relevé seulement là où la pénétration est mesurée, image par image.
    if per_frame_foot_lock:
        try:
            fixes = _foot_lock_per_frame(rig, ground_z, f0, f1)
            report["steps"]["foot_lock_per_frame"] = fixes
        except Exception as exc:
            report["steps"]["foot_lock_per_frame_error"] = str(exc)

    _to_object_mode()
    return report
