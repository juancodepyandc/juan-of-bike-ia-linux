# Archivé le 28/11/2026 depuis application/python-services/mocap_bake_bpy.py (commit 434d5bf, inchangé jusqu'à b9f09ad) :
# lignes 151-242 (sanitize_bvh_root, version qui lisait les canaux de la racine par indices de colonne figés) et la
# politique de run_mocap_bake qui l'appliquait par défaut à tout rig non Mixamo (translation racine à zéro, lacet
# dé-tendancé, AURORA_MOCAP_KEEP_ROOT_TRANS / AURORA_MOCAP_LOCK_YAW).
# Défauts prouvés par tests_agi/test_mouvement_transfert_contre.py (contre-preuve du 21/11/2026) : colonnes 0-2 mises
# à zéro et colonne 4 « lacet » sans lire CHANNELS — une racine « Yrotation Xrotation Zrotation » perdait une
# flexion de 60°, une racine sans canal de position toute sa rotation ; le retrait de la tendance du lacet effaçait
# le demi-tour d'un mouvement qui se retourne (90° d'écart mesuré par transfert_mouvement.comparer_bvh), sans
# raison physique mesurée. Remplacé par : sanitize_bvh_root lisant les canaux par leur nom (position seule, jamais
# le lacet) et appliquée seulement quand la mesure d'étirement des os de déformation le commande.
# Code mort : jamais importé.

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



# --- extrait de run_mocap_bake (politique par défaut retirée) ---
#     # Translation racine. Sur un rig RIGIFY, le canal Hips du BVH pilote le contrôle torso et un chemin de ~5 m
#     # déchirait chemise et cheveux (13/07/2026) : la translation est mise à zéro (marche sur place) — voie Rigify,
#     # non mesurée par l'instrument de fidélité. Sur un rig MIXAMO, Hips est la racine rigide : la translation
#     # déplace le corps entier sans rien déchirer, et la retirer fait glisser le pied d'appui ; elle est gardée.
#     _tmp_bvh_files: list[str] = []
#     _is_mixamo = any("mixamo" in b.name.lower() for b in rig.data.bones)
#     _keep_root = os.environ.get("AURORA_MOCAP_KEEP_ROOT_TRANS", "0") == "1" or _is_mixamo
#     if _keep_root:
#         report["steps"]["sanitize_bvh"] = "root_translation_KEPT (mixamo anti-skate)" if _is_mixamo else "root_translation_kept (env)"
#     if not _keep_root:
#         import tempfile as _tf
#         with _tf.NamedTemporaryFile(suffix="_inplace.bvh", delete=False) as _tfh2:
#             sanitized = _tfh2.name
#         _tmp_bvh_files.append(sanitized)
#         try:
#             lock_yaw = os.environ.get("AURORA_MOCAP_LOCK_YAW", "1") != "0"
#             sanitize_bvh_root(bvh_path, sanitized, lock_yaw=lock_yaw)
#             bvh_path = sanitized
#             report["steps"]["sanitize_bvh"] = (
#                 "root_translation_zeroed" + (",yaw_detrended" if lock_yaw else "")
#             )
#         except Exception as exc:
#             report["steps"]["sanitize_bvh_error"] = str(exc)
# 
