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
ce qu'elle aurait fait est mesuré et rapporté (``retouches_ecartees``). La mise à zéro de la translation racine et le
retrait de la tendance du lacet, appliqués avant à tout rig non Mixamo sans mesure, sont archivés
(archives/mouvement_transfert_20261121/mocap_bake_bpy_racine_et_lacet.py). Restent, chacune commandée par une mesure :
le retrait de la translation racine seulement si les os de déformation s'étirent dans le clip transféré
(``_etirement_des_os``) et si ce retrait les étire moins, et le relèvement d'un pied IK sous le sol (pénétration
mesurée image par image).

Monde commun : la convention d'axes du BVH (+Y vertical pour la plupart, +Z pour d'autres) est mesurée sur les deux
squelettes avant l'import et lui est donnée (``_convention_d_axes_du_bvh``) ; une source restée d'une autre
convention après l'import est refusée en le disant (garde de ``put_in_t_poses``), jamais livrée couchée.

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


def sanitize_bvh_root(src: str, dst: str, lock_yaw: bool = False) -> dict:
    """Copie du BVH dont la racine ne se déplace plus (marche sur place) : seuls ses canaux de POSITION, lus par
    leur nom dans l'en-tête (« CHANNELS »), sont mis à zéro ; ses rotations et tout le reste sont recopiés tels quels.

    Ce n'est plus une étape par défaut : ``run_mocap_bake`` ne l'emploie que si la mesure d'étirement des os le
    commande (voir ``_etirement_des_os``). L'ancienne version lisait la position aux colonnes 0 à 2 et « le lacet »
    à la colonne 4 sans lire les canaux : sur une racine « Yrotation Xrotation Zrotation » elle effaçait une flexion
    du buste, et sur une racine sans canal de position toute sa rotation (contre-preuve du 21/11/2026).

    ``lock_yaw`` (retrait de la tendance du lacet de la racine) est archivé dans
    archives/mouvement_transfert_20261121/ : il retirait le demi-tour d'un mouvement qui se retourne (90° d'écart
    mesuré par comparer_bvh), sans raison physique. Le demander est une erreur dite, pas un repli silencieux.
    Rend ce qui a été fait (canaux de la racine, colonnes mises à zéro, images écrites).
    """
    import transfert_mouvement as tm

    if lock_yaw:
        raise ValueError("retrait du lacet de la racine archivé (archives/mouvement_transfert_20261121/) : il "
                         "efface un demi-tour du mouvement source sans raison physique mesurée")
    bvh = tm.lire_bvh(src)
    racine = bvh["parents"].index(-1)
    debut = sum(len(c) for c in bvh["canaux"][:racine])
    colonnes = [debut + k for k, c in enumerate(bvh["canaux"][racine]) if c.lower().endswith("position")]
    mouvement = bvh["mouvement"].copy()
    mouvement[:, colonnes] = 0.0
    import re

    texte = open(src, "r", encoding="utf-8", errors="replace").read()
    m = re.search(r"(?m)^\s*MOTION\b", texte)
    entete = texte[:m.start() if m else texte.index("MOTION")]
    lignes = [entete.rstrip("\n"), "MOTION", "Frames: %d" % len(mouvement), "Frame Time: %.9g" % bvh["pas_s"]]
    lignes += [" ".join("%.6f" % v for v in ligne) for ligne in mouvement]
    with open(dst, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes) + "\n")
    return {"canaux_racine": list(bvh["canaux"][racine]), "colonnes_mises_a_zero": colonnes,
            "images": int(len(mouvement)), "ecart_images_source": bvh.get("ecart_images")}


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
        # L'addon attrape les exceptions de ses opérateurs, les imprime et termine : un refus de la loi doit
        # remonter avec son motif (lu par _load_and_retarget), pas devenir « loi jamais appliquée ».
        try:
            poser_la_correspondance(self, context)
        except Exception as exc:
            rapport["refus"] = str(exc)
            raise

    def poser_la_correspondance(self, context):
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
        # Loi 0 (monde commun), vérifiée après l'import sur les os que l'addon a appariés : la pose de
        # correspondance ne doit jamais absorber un changement de convention d'axes (elle coucherait le personnage :
        # source +Z vertical, contre-preuve du 21/11/2026). L'import a reçu la convention mesurée avant lui
        # (_convention_d_axes_du_bvh) ; s'il reste un quart ou un demi-tour d'axes, l'étape le dit et s'arrête.
        seg_s = np.array([tete(b.srcBone, ms) - tete(anims[parents[k]].srcBone, ms)
                          for k, b in enumerate(anims) if parents[k] >= 0]).reshape(-1, 3)
        seg_c = np.array([tete(b.trgBone, mt) - tete(anims[parents[k]].trgBone, mt)
                          for k, b in enumerate(anims) if parents[k] >= 0]).reshape(-1, 3)
        al = tm.alignement_des_mondes(seg_s, seg_c)
        rapport["monde_apres_import"] = dict({k: v for k, v in al.items() if k != "G"},
                                             G=np.asarray(al["G"]).round(6).tolist())
        # Seule une verticale différente est refusée : un lacet (la cible regarde ailleurs que la source) est un
        # écart de pose que la correspondance porte, comme avant (redresser_la_verticale). G est une rotation du
        # cube : zᵀ·G·z vaut exactement 1 (même verticale), 0 (couchée) ou −1 (à l'envers).
        haut = np.array([0.0, 0.0, 1.0])
        if al["estime"] and not al["ambigu"] and float(haut @ np.asarray(al["G"]) @ haut) < 0.5:
            _, vers = tm.axes_d_import(al["G"])     # direction (monde de Blender) que G amène sur la verticale +Z
            raise RuntimeError(
                "verticale de la source différente de celle de la cible après import (la verticale de la source "
                "est l'axe %s du monde, celle de la cible +Z ; rotation d'axes de %.0f°) : la pose de "
                "correspondance absorberait ce tour et coucherait le personnage — transfert refusé (axes donnés à "
                "l'import : %s)" % (vers, al["rotation_deg"], rapport.get("axes_d_import", "par défaut")))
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
                       target_rig: str = "", rapport: dict | None = None,
                       axes: tuple[str, str] | None = None) -> None:
    """mcp.load_and_retarget sous la loi de correspondance (voir _installer_loi_de_correspondance).

    `axes` : (axis_forward, axis_up) du BVH mesurés par _convention_d_axes_du_bvh, passés à l'import (orientation
    « Manual » de l'addon) ; sans eux l'import suppose un BVH +Y vertical, et la garde de put_in_t_poses vérifie."""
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
    if axes:
        kwargs.update({"orientation": "Manual", "axis_forward": axes[0], "axis_up": axes[1]})
        rapport["axes_d_import"] = {"axis_forward": axes[0], "axis_up": axes[1]}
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
    if rapport.get("refus"):
        raise RuntimeError(rapport["refus"])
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


# Pénétration du sol : une tête d'os plus basse que le sol au-delà de l'arrondi des positions (simple précision :
# ≈ 1e-7 m à un mètre de l'origine, ×100) est sous le sol (définition, pas un seuil de qualité). Elle est relevée
# exactement au sol, sans marge ajoutée.
PENETRATION_NUMERIQUE_M = 1e-5


def _foot_lock_per_frame(rig, ground_z: float, frame_start: int, frame_end: int) -> int:
    """Pied IK sous le sol : relevé seulement là où la pénétration est mesurée, image par image.

    Le relèvement est un déplacement vertical du monde (0, 0, dz) (Blender : +Z vertical), ramené dans l'espace
    local du contrôle par Blender lui-même (``convert_space`` POSE → LOCAL) : aucun axe local n'est supposé
    vertical (l'ancienne version poussait l'axe local Y de foot_ik, juste pour un seul repère de Rigify).
    Limite : la tête de l'os est la cheville, pas la semelle ; une semelle sous le sol avec la cheville au-dessus
    n'est pas vue. Rend le nombre de clés posées.
    """
    import mathutils as _mu

    _to_pose_mode(rig)
    corrections = 0
    depsgraph = bpy.context.evaluated_depsgraph_get()
    vers_armature = rig.matrix_world.inverted().to_3x3()
    for side in ("L", "R"):
        foot = rig.pose.bones.get(f"foot_ik.{side}") or rig.pose.bones.get(f"foot.{side}")
        if foot is None:
            continue
        for f in range(frame_start, frame_end + 1):
            bpy.context.scene.frame_set(f)
            depsgraph.update()
            dz = ground_z - (rig.matrix_world @ foot.head).z
            if dz <= PENETRATION_NUMERIQUE_M:
                continue
            voulu = foot.matrix.copy()
            voulu.translation = voulu.translation + vers_armature @ _mu.Vector((0.0, 0.0, dz))
            locale = rig.convert_space(pose_bone=foot, matrix=voulu, from_space="POSE", to_space="LOCAL")
            foot.location = locale.to_translation()
            try:
                foot.keyframe_insert(data_path="location", frame=f)
                corrections += 1
            except Exception:  # noqa: BLE001 - un canal verrouillé ne reçoit pas de clé ; compté comme non corrigé
                pass
    return corrections


# Un os de déformation est rigide : posé, il garde sa longueur de liaison. Écart relatif toléré : définition
# numérique (matrices de pose en simple précision, ≈ 1e-7 relatif ; contraintes de Blender résolues en simple
# précision), quatre ordres de grandeur au-dessus, très en dessous de tout étirement visible. Mesuré le 28/11/2026
# sur un transfert réel (escrimeuse, 52 os, 196 images, translation gardée) : 3,6·10⁻⁵ au pire
# (application/output/3d/juge/mouvement_transfert/20261128/escrimeuse_transfert_20261128.transfert.json).
ETIREMENT_NUMERIQUE = 1e-3


def _etirement_des_os(rig, f0: int, f1: int) -> dict:
    """Étirement des os de déformation au cours du clip : |longueur posée / longueur de liaison − 1|, maximum sur
    les os et les images, l'os et l'image où il est atteint, et le nombre d'images où un os s'étire au-delà de
    ``ETIREMENT_NUMERIQUE``. Un os étiré tire la peau qu'il porte : c'est la raison physique mesurée qui peut seule
    commander le retrait de la translation racine (voir run_mocap_bake). Les maillages sont masqués le temps de la
    mesure (seul le squelette est évalué) puis rétablis."""
    deform = [pb for pb in rig.pose.bones if pb.bone.use_deform and pb.bone.length > 0.0]
    if not deform:
        return {"mesurable": False, "motif": "aucun os de déformation"}
    scn = bpy.context.scene
    courant = scn.frame_current
    masques = [o for o in scn.objects if o.type == "MESH" and not o.hide_viewport]
    pire, os_pire, image_pire, images_etirees = 0.0, None, None, 0
    try:
        for o in masques:
            o.hide_viewport = True
        for f in range(f0, f1 + 1):
            scn.frame_set(f)
            etiree = False
            for pb in deform:
                e = abs((pb.tail - pb.head).length / pb.bone.length - 1.0)
                if e > pire:
                    pire, os_pire, image_pire = e, pb.name, f
                etiree = etiree or e > ETIREMENT_NUMERIQUE
            images_etirees += int(etiree)
    finally:
        for o in masques:
            o.hide_viewport = False
        scn.frame_set(courant)
    return {"mesurable": True, "os": len(deform), "images": f1 - f0 + 1, "ecart_relatif_max": round(pire, 6),
            "os_le_plus_etire": os_pire, "image": image_pire, "images_etirees": images_etirees,
            "tolerance": ETIREMENT_NUMERIQUE, "etire": pire > ETIREMENT_NUMERIQUE}


def _convention_d_axes_du_bvh(rig, bvh: dict) -> dict:
    """Convention d'axes du BVH (loi 0 de transfert_mouvement), mesurée AVANT l'import.

    La rotation de Wahba qui amène les segments du BVH au repos (monde du fichier) sur ceux de la cible à la
    liaison (monde de Blender), arrondie à la rotation du cube la plus proche (alignement_des_mondes), est celle que
    l'import doit appliquer ; ses antécédents de l'avant (+Y) et du haut (+Z) de Blender sont les ``axis_forward``
    et ``axis_up`` de l'import (axes_d_import). Os appariés par leurs noms et leurs hiérarchies (apparier) ; sans
    appariement, rien n'est estimé (motif), l'import garde sa convention +Y et put_in_t_poses vérifie après lui."""
    import numpy as np
    import transfert_mouvement as tm

    os_ = list(rig.data.bones)
    rang = {b.name: k for k, b in enumerate(os_)}
    parents = [rang[b.parent.name] if b.parent is not None else -1 for b in os_]
    mw = rig.matrix_world
    tetes = np.array([list(mw @ b.head_local) for b in os_], dtype=np.float64).reshape(-1, 3)
    paires = tm.apparier(bvh["noms"], [b.name for b in os_], parents_source=bvh["parents"], parents_cible=parents)
    if len(paires) < tm.APPARIEMENT_MINIMAL:
        return {"estime": False, "paires": len(paires),
                "motif": "os du BVH et du squelette non appariés par leurs noms (%d paire(s)) : convention d'axes "
                         "non estimée avant l'import" % len(paires)}
    seg_s, seg_c = tm.segments_apparies(paires, tm.cinematique_bvh(bvh)["positions_repos"], bvh["parents"], tetes,
                                        parents)
    al = tm.alignement_des_mondes(seg_s, seg_c)
    # axe_vertical_source / axe_avant_source d'alignement_des_mondes supposent une cible +Y vertical (glTF) : ici la
    # cible est dans le monde de Blender (+Z), ce sont axis_up / axis_forward qui les disent.
    sortie = dict({k: v for k, v in al.items() if k not in ("G", "axe_vertical_source", "axe_avant_source")},
                  G=np.asarray(al["G"]).round(6).tolist(), paires=len(paires))
    if al["estime"] and not al["ambigu"]:
        # Verticale seule (redresser_la_verticale), à partir de la conversion par défaut de l'import (−Z, Y) : un
        # lacet donné à l'import échangeait la gauche et la droite de la source dans l'outil de transfert.
        conversion = tm.redresser_la_verticale(al["G"], (0.0, 0.0, 1.0), tm.rotation_d_import("-Z", "Y"))
        sortie["axis_forward"], sortie["axis_up"] = tm.axes_d_import(conversion)
        sortie["lacet_laisse_a_la_correspondance_deg"] = round(
            float(np.degrees(tm.angle_de_rotation(conversion.T @ np.asarray(al["G"])))), 3)
    return sortie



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
    if _bvh.get("ecart_images"):
        report["steps"]["bvh_incomplet"] = _bvh["ecart_images"]

    # Loi 0 : la convention d'axes du BVH est mesurée sur les deux squelettes et donnée à l'import.
    try:
        convention = _convention_d_axes_du_bvh(rig, _bvh)
    except Exception as exc:  # noqa: BLE001 - mesure manquée : dite, et la garde de put_in_t_poses vérifie
        convention = {"estime": False, "motif": "mesure impossible : %r" % (exc,)}
    report["steps"]["convention_d_axes"] = convention
    axes = (convention["axis_forward"], convention["axis_up"]) if convention.get("axis_up") else None
    print("MOCAP_INFO: convention d'axes du BVH %s (%s)" % (
        "avant %s, haut %s" % axes if axes else "non estimée",
        convention.get("motif") or "rotation d'axes %s°, écart de Wahba %s°" % (
            convention.get("rotation_deg"), convention.get("residu_deg"))), flush=True)

    _is_mixamo = any("mixamo" in b.name.lower() for b in rig.data.bones)
    cible_connue = "Mixamo" if _is_mixamo else ""
    f0, f1 = 1, images_source        # le BVH est importé à partir de l'image 1 : le clip couvre ses images 1..N

    def transferer(chemin: str) -> dict:
        rapport_transfert: dict = {}
        _load_and_retarget(rig, chemin, use_nla=False, target_rig=cible_connue, rapport=rapport_transfert, axes=axes)
        rapport_transfert["cles_hors_source_retirees"] = _retirer_cles_hors_source(rig, f0, f1)
        return rapport_transfert

    transfert = transferer(bvh_path)
    report["steps"]["retarget"] = "ok"

    # Translation racine : c'est le mouvement source, gardée sur tout squelette (la retirer fait glisser le pied
    # d'appui). Une seule raison physique peut la retirer : des os de déformation qui s'étirent dans le clip
    # transféré (un squelette est rigide ; un os étiré déchire la peau qu'il porte — cas vu le 13/07/2026 sur un rig
    # Rigify dont le contrôle torso recevait la translation). Si la mesure le montre, le transfert est refait sans
    # translation (sanitize_bvh_root) et ce second clip n'est gardé que s'il étire moins ; les deux mesures sont
    # rapportées. La retouche archivée (translation à zéro et lacet dé-tendancé pour tout rig non Mixamo, sans
    # mesure) est dans archives/mouvement_transfert_20261121/mocap_bake_bpy_racine_et_lacet.py.
    racine: dict = {"translation": "gardée"}
    try:
        racine["etirement_avec_translation"] = _etirement_des_os(rig, f0, f1)
    except Exception as exc:  # noqa: BLE001 - une mesure manquée est rapportée ; la translation reste celle de la source
        racine["etirement_avec_translation"] = {"mesurable": False, "motif": repr(exc)}
    a_des_positions = any(c.lower().endswith("position") for c in _bvh["canaux"][_bvh["parents"].index(-1)])
    if racine["etirement_avec_translation"].get("etire") and a_des_positions:
        import tempfile as _tf

        act_avec = rig.animation_data.action
        act_avec.use_fake_user = True          # le second transfert remplace l'action active : celle-ci est gardée
        with _tf.NamedTemporaryFile(suffix="_sur_place.bvh", delete=False) as _fh:
            sur_place = _fh.name
        try:
            racine["sans_translation"] = sanitize_bvh_root(bvh_origine, sur_place)
            transfert_sur_place = transferer(sur_place)
            racine["etirement_sans_translation"] = _etirement_des_os(rig, f0, f1)
            act_sans = rig.animation_data.action
            if (racine["etirement_sans_translation"]["ecart_relatif_max"]
                    < racine["etirement_avec_translation"]["ecart_relatif_max"]):
                racine["translation"] = "retirée : étirement mesuré %.4g → %.4g" % (
                    racine["etirement_avec_translation"]["ecart_relatif_max"],
                    racine["etirement_sans_translation"]["ecart_relatif_max"])
                bpy.data.actions.remove(act_avec)
                transfert = transfert_sur_place
            else:
                racine["translation"] = "gardée : la retirer n'étire pas moins"
                rig.animation_data.action = act_avec
                act_avec.use_fake_user = False
                bpy.data.actions.remove(act_sans)
        except Exception as exc:  # noqa: BLE001 - le second transfert a échoué : le premier reste, et c'est dit
            racine["translation"] = "gardée : transfert sans translation impossible (%r)" % (exc,)
            if bpy.data.actions.get(act_avec.name) is not None:
                rig.animation_data.action = act_avec
                act_avec.use_fake_user = False
        finally:
            try:
                os.unlink(sur_place)
            except OSError:
                pass
    report["steps"]["racine"] = racine

    act = rig.animation_data.action
    act.name = tm.nom_du_clip(nom_du_clip, bvh_origine)
    transfert["nom_du_clip"] = act.name
    report["steps"]["transfert"] = transfert
    try:
        report["steps"]["retouches_ecartees"] = _mesurer_retouches_ecartees(rig)
    except Exception as exc:  # noqa: BLE001 - une mesure manquée est rapportée, le transfert reste valable
        report["steps"]["retouches_ecartees"] = {"mesurable": False, "motif": repr(exc)}

    scn = bpy.context.scene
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
