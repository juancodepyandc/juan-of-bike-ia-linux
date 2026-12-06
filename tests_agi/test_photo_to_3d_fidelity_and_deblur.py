"""Tests unitaires et d'intégration pour la fidélité Photo -> 3D, diagnostic/défloutage,
détourage conscient des accessoires, absence de biais museau/vêtements et rangement propre.
"""
from __future__ import annotations

import io
import json
import math
import os
import sys
import types
from pathlib import Path

import cv2
import numpy as np
import pytest
import trimesh
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
PY_SERVICES = REPO_ROOT / "application" / "python-services"
if str(PY_SERVICES) not in sys.path:
    sys.path.insert(0, str(PY_SERVICES))

import anatomie_vues_3d as av3d  # noqa: E402
import aurora_3d_pipeline as pipe  # noqa: E402
import livraison_organisee as lo  # noqa: E402
import photo_rectifier as pr  # noqa: E402


def _make_detailed_character_rgb(size: int = 1024) -> np.ndarray:
    im = Image.new("RGB", (size, size), (255, 255, 255))
    d = ImageDraw.Draw(im)
    s = size / 512.0
    d.ellipse([int(120 * s), int(40 * s), int(390 * s), int(290 * s)], fill=(238, 226, 210), outline=(18, 18, 20), width=max(2, int(4 * s)))
    d.ellipse([int(150 * s), int(270 * s), int(360 * s), int(485 * s)], fill=(70, 120, 195), outline=(18, 18, 20), width=max(2, int(4 * s)))
    d.rectangle([int(165 * s), int(265 * s), int(345 * s), int(310 * s)], fill=(210, 40, 40), outline=(18, 18, 20), width=max(2, int(3 * s)))
    d.ellipse([int(205 * s), int(130 * s), int(235 * s), int(165 * s)], fill=(25, 25, 30))
    d.ellipse([int(275 * s), int(130 * s), int(305 * s), int(165 * s)], fill=(25, 25, 30))
    arr = np.asarray(im, dtype=np.uint8).copy()
    yy, xx = np.mgrid[0:size, 0:size]
    pat = (np.sin(xx * 0.08) * np.cos(yy * 0.08) * 14.0).astype(np.int16)
    mask = (arr.min(axis=2) < 250) & (arr.max(axis=2) > 40)
    arr[mask] = np.clip(arr[mask].astype(np.int16) + pat[mask, None], 0, 255).astype(np.uint8)
    return arr


def _make_flat_cartoon_with_scarf_and_star(path: Path, size: int = 384) -> Path:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    s = size / 384.0
    # Oreilles et tête blanches à visage plat (contours d'encre nets)
    d.ellipse([int(132 * s), int(24 * s), int(172 * s), int(120 * s)], fill=(244, 244, 246, 255), outline=(15, 15, 18, 255), width=4)
    d.ellipse([int(212 * s), int(24 * s), int(252 * s), int(120 * s)], fill=(244, 244, 246, 255), outline=(15, 15, 18, 255), width=4)
    d.ellipse([int(116 * s), int(92 * s), int(268 * s), int(226 * s)], fill=(246, 246, 248, 255), outline=(15, 15, 18, 255), width=4)
    # Corps blanc aplati + pattes
    d.ellipse([int(132 * s), int(220 * s), int(252 * s), int(344 * s)], fill=(244, 244, 246, 255), outline=(15, 15, 18, 255), width=4)
    d.ellipse([int(138 * s), int(324 * s), int(184 * s), int(360 * s)], fill=(240, 240, 244, 255), outline=(15, 15, 18, 255), width=3)
    d.ellipse([int(200 * s), int(324 * s), int(246 * s), int(360 * s)], fill=(240, 240, 244, 255), outline=(15, 15, 18, 255), width=3)
    # Écharpe rouge nouée au cou
    d.rectangle([int(128 * s), int(210 * s), int(256 * s), int(242 * s)], fill=(218, 28, 32, 255), outline=(15, 15, 18, 255), width=3)
    d.polygon(
        [(int(214 * s), int(238 * s)), (int(242 * s), int(238 * s)), (int(258 * s), int(288 * s)), (int(224 * s), int(288 * s))],
        fill=(218, 28, 32, 255),
        outline=(15, 15, 18, 255),
    )
    # Petite étoile/marque orange vive sur la joue droite
    cx, cy = int(228 * s), int(172 * s)
    pts_star = []
    for k in range(10):
        ang = math.radians(-90 + 36 * k)
        rad = (15 if k % 2 == 0 else 7) * s
        pts_star.append((int(round(cx + rad * math.cos(ang))), int(round(cy + rad * math.sin(ang)))))
    d.polygon(pts_star, fill=(248, 138, 18, 255))
    # Yeux et petit nez plat
    d.ellipse([int(156 * s), int(142 * s), int(176 * s), int(166 * s)], fill=(22, 22, 26, 255))
    d.ellipse([int(206 * s), int(142 * s), int(226 * s), int(166 * s)], fill=(22, 22, 26, 255))
    d.ellipse([int(186 * s), int(168 * s), int(198 * s), int(178 * s)], fill=(240, 120, 140, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, format="PNG")
    return path


def test_blur_sensor_and_restoration_four_synthetic_cases(monkeypatch):
    monkeypatch.setenv("AURORA_RECTIFIER_DEVICE", "cpu")
    sharp = _make_detailed_character_rgb(1024)

    # 1. Image nette haute résolution -> aucune dégradation
    d_sharp = pr.diagnostiquer_flou_et_degradation(sharp)
    assert d_sharp["est_floue"] is False
    assert d_sharp["type_flou"] == "aucun"
    assert d_sharp["basse_resolution"] is False
    assert d_sharp["compression_jpeg_forte"] is False
    assert d_sharp["flou_optique_defocus"] is False
    assert d_sharp["flou_mouvement"] is False

    # 2. Basse résolution + JPEG forte compression (q=15) -> RealESRGAN + guidage contours
    small = cv2.resize(sharp, (320, 320), interpolation=cv2.INTER_AREA)
    buf = io.BytesIO()
    Image.fromarray(small).save(buf, format="JPEG", quality=15)
    jpeg15 = np.asarray(Image.open(io.BytesIO(buf.getvalue())).convert("RGB"))
    d_jpeg = pr.diagnostiquer_flou_et_degradation(jpeg15)
    assert d_jpeg["est_floue"] is True
    assert d_jpeg["basse_resolution"] is True
    assert d_jpeg["compression_jpeg_forte"] is True
    assert d_jpeg["jpeg_blockiness"] > 1.22

    rest_j, info_j = pr.restaurer_nettete_photo(jpeg15, d_jpeg, medium="dessin_2d_plat")
    assert info_j["applique"] is True
    assert 1408 <= max(rest_j.shape[:2]) <= 1536
    assert abs(info_j["ratio_apres"] - info_j["ratio_avant"]) < 0.01
    if any(e.startswith("upscale:RealESRGAN") for e in info_j["etapes"]):
        assert info_j["edge_width_apres_px"] <= info_j["edge_width_avant_px"]
    else:
        # Sans RealESRGAN (torch absent), l'agrandissement est un Lanczos renforcé : la largeur des contours se compare
        # à la même échelle, ramenée à la taille d'origine (un contour net agrandi 4,5 fois mesure 4,5 fois plus).
        echelle = max(rest_j.shape[:2]) / float(max(jpeg15.shape[:2]))
        assert info_j["edge_width_apres_px"] / echelle <= info_j["edge_width_avant_px"]

    # 3. Flou optique defocus (sigma=3.5)
    defocus = cv2.GaussianBlur(sharp, (0, 0), sigmaX=3.5, sigmaY=3.5)
    d_def = pr.diagnostiquer_flou_et_degradation(defocus)
    assert d_def["est_floue"] is True
    assert d_def["flou_optique_defocus"] is True
    assert d_def["flou_mouvement"] is False
    assert d_def["type_flou"] == "defocus"
    assert d_def["edge_width_p50_px"] > 2.6

    rest_d, info_d = pr.restaurer_nettete_photo(defocus, d_def, medium="photo_reelle")
    assert info_d["applique"] is True
    assert info_d["edge_width_apres_px"] < info_d["edge_width_avant_px"]
    assert abs(info_d["ratio_apres"] - info_d["ratio_avant"]) < 0.01
    assert rest_d.shape[0] >= 1024

    # 4. Flou directionnel de mouvement (L=11 px, angle=25 deg)
    ksize = 15
    psf = np.zeros((ksize, ksize), dtype=np.float32)
    c = ksize // 2
    rad = math.radians(25.0)
    cv2.line(
        psf,
        (int(round(c - 5.0 * math.cos(rad))), int(round(c - 5.0 * math.sin(rad)))),
        (int(round(c + 5.0 * math.cos(rad))), int(round(c + 5.0 * math.sin(rad)))),
        1.0,
        1,
        lineType=cv2.LINE_AA,
    )
    psf /= psf.sum()
    motion = cv2.filter2D(sharp, -1, psf, borderType=cv2.BORDER_REPLICATE)
    d_mot = pr.diagnostiquer_flou_et_degradation(motion)
    assert d_mot["est_floue"] is True
    assert d_mot["flou_mouvement"] is True
    assert d_mot["type_flou"] == "mouvement"
    assert d_mot["motion_anisotropy"] > 0.42
    assert d_mot["edge_width_p50_px"] > 2.3

    rest_m, info_m = pr.restaurer_nettete_photo(motion, d_mot, medium="photo_reelle")
    assert info_m["applique"] is True
    assert info_m["edge_width_apres_px"] < info_m["edge_width_avant_px"]
    assert abs(info_m["ratio_apres"] - info_m["ratio_avant"]) < 0.01
    assert rest_m.shape[0] >= 1024


def test_faithful_2d_shading_preserves_scarf_star_and_flat_face_prompt(tmp_path: Path, monkeypatch):
    ref_p = _make_flat_cartoon_with_scarf_and_star(tmp_path / "flat_char.png", size=384)
    out_p = tmp_path / "shaded_char.png"

    # Vérifier d'abord en conservant la grille exacte (IoU pixel-à-pixel >= 0.98)
    out_same = tmp_path / "shaded_same.png"
    res_same = av3d.volumiser_reference_2d_fidele(ref_p, out_same, canvas_size=None)
    assert res_same["ok"] is True
    assert res_same["iou_pixel"] >= 0.98

    fid = av3d.verifier_fidelite_geometrique_et_chromatique(out_same, ref_p, min_iou=0.98)
    assert fid["ok"] is True, fid
    assert fid["iou_canvas"] >= 0.98
    assert fid["regions_ref"] >= 2  # écharpe rouge + étoile orange détectées automatiquement
    assert fid["conservation_chromatique"] == 1.0

    # Vérifier le centrage 1024x1024 + conservation 100 % des régions chromatiques saillantes
    res_1024 = av3d.volumiser_reference_2d_fidele(ref_p, out_p, canvas_size=1024)
    assert res_1024["ok"] is True
    fid_1024 = av3d.verifier_fidelite_geometrique_et_chromatique(out_p, ref_p, min_iou=0.97)
    assert fid_1024["ok"] is True, fid_1024
    assert fid_1024["conservation_chromatique"] == 1.0

    # Aucun biais museau de chien ni interdiction de vêtement lorsqu'un accessoire est présent
    anat_plat = {
        "est_cartoon_2d_plat": True,
        "profil_facial_type": "visage_plat",
        "accessoires_et_marques_en": "red knotted scarf around neck, orange star mark on right cheek",
        "vetements_presents": False,  # même si vetements_presents=False, l'écharpe interdit _NO_CLOTHING_WORDS
        "morphologie_espece_en": "white cartoon rabbit character with flat round face",
        "tete_face_canonique_en": "flat rounded face with small pink nose and two dark eyes",
        "torse_3d_en": "rounded 3D white body",
        "appendices_medians_dos_en": "small round tail",
        "bras_gauche_droite_apose_en": "two short arms in A-pose",
        "jambes_gauche_droite_en": "two rounded legs",
        "a_truffe_proeminente_coloree": False,
        "pose_non_canonique_ou_triche_2d": False,
        "angle_vue_ancre": "face",
    }
    pos, neg = av3d._construire_prompt_face_canonique(anat_plat, 1)
    assert "conical snout" not in pos.lower()
    assert "no elongated dog or wolf snout" in pos.lower()
    assert "red knotted scarf, orange star mark on right cheek" in pos.lower() or "red knotted scarf around neck" in pos.lower()
    for forbidden_w in av3d._NO_CLOTHING_WORDS:
        assert forbidden_w not in neg.lower()

    corr = av3d._directives_correction_face({"vraie_vue_de_face_0_deg": False, "meme_personnage": False}, anat_plat)
    assert not any("protruding snout" in c.lower() or "conical snout" in c.lower() for c in corr)

    # Test de la porte de fidélité stricte qui rejette une dérive FLUX perdant l'écharpe/étoile
    anat_drift = dict(anat_plat)
    anat_drift["pose_non_canonique_ou_triche_2d"] = True
    monkeypatch.setattr(av3d, "assurer_comfyui", lambda **k: True)
    monkeypatch.setattr(av3d, "decharger_ollama_vram", lambda *a, **k: 0)
    monkeypatch.setattr(av3d, "liberer_comfyui_vram", lambda *a, **k: True)

    drifted_png = tmp_path / "drifted_flux.png"
    drifted_im = Image.new("RGB", (384, 384), (255, 255, 255))
    drifted_draw = ImageDraw.Draw(drifted_im)
    drifted_draw.ellipse([120, 70, 260, 320], fill=(160, 125, 95))  # marron sans écharpe rouge ni étoile orange !
    drifted_im.save(drifted_png)

    monkeypatch.setattr(
        av3d,
        "_executer_flux_synth",
        lambda *a, **k: {"ok": True, "reference_path": str(drifted_png)},
    )
    monkeypatch.setattr(
        av3d,
        "verifier_face_3d_canonique",
        lambda *a, **k: {
            "ok": True,
            "score_criteres": 5,
            "meme_personnage": True,
            "vraie_vue_de_face_0_deg": True,
            "deux_bras_apose_separes": True,
            "pas_appendice_dorsal_sur_flanc": True,
            "volume_3d_plein_corps_entier": True,
            "corrections_en": [],
        },
    )
    res_fid_gate = av3d.synthetiser_face_3d_canonique(
        [str(ref_p)],
        anat_drift,
        tmp_path / "gate_out",
        "test_fid",
        mode_intention="fidelite_stricte",
        semantique={"mode_intention": "fidelite_stricte", "medium_origine": "dessin_2d_plat", "nature_sujet": "personnage_cartoon_2d"},
    )
    assert res_fid_gate["ok"] is True
    assert res_fid_gate["verdict"]["mode"] == "fidelite_stricte_repli_lumo_2d"
    fid_after_gate = av3d.verifier_fidelite_geometrique_et_chromatique(res_fid_gate["face_3d_png"], ref_p, min_iou=0.95)
    assert fid_after_gate["conservation_chromatique"] == 1.0

    # En mode fidélité stricte sur photo réelle, FLUX ne doit jamais être appelé
    flux_calls: list[int] = []
    monkeypatch.setattr(av3d, "_executer_flux_synth", lambda *a, **k: flux_calls.append(1) or {"ok": False})
    res_photo = av3d.synthetiser_face_3d_canonique(
        [str(ref_p)],
        {"est_cartoon_2d_plat": False, "angle_vue_ancre": "trois_quarts", "pose_non_canonique_ou_triche_2d": False},
        tmp_path / "photo_direct",
        "real_photo",
        mode_intention="fidelite_stricte",
        semantique={"mode_intention": "fidelite_stricte", "medium_origine": "photo_reelle", "nature_sujet": "personne_reelle"},
    )
    assert res_photo["ok"] is True
    assert res_photo["verdict"]["mode"] == "fidelite_stricte_photo_directe"
    assert flux_calls == []


def test_cutout_keeps_nearby_accessory_and_removes_peripheral_banner(monkeypatch):
    import rembg

    h, w = 256, 256
    rgb = np.full((h, w, 3), 255, dtype=np.uint8)
    alpha_raw = np.zeros((h, w), dtype=np.uint8)

    # Sujet principal centré
    rgb[72:216, 92:164] = (230, 225, 232)
    alpha_raw[72:216, 92:164] = 255
    # Petit accessoire flottant proche (< 6 % diag ~ 21 px) au-dessus de la tête (couronne/étoile ~0.8 % aire)
    rgb[54:66, 118:138] = (250, 175, 25)
    alpha_raw[54:66, 118:138] = 255
    # Bandeau de texte horizontal périphérique au bord inférieur
    rgb[242:253, 20:236] = (40, 40, 45)
    alpha_raw[242:253, 20:236] = 255

    seen_models: list[str] = []

    def fake_session(name: str):
        seen_models.append(name)
        return name

    monkeypatch.setattr(pr, "_get_rembg_session", fake_session)
    monkeypatch.setattr(
        rembg,
        "remove",
        lambda im, session=None: Image.fromarray(np.dstack([rgb, alpha_raw]), mode="RGBA"),
    )

    out_im, info = pr.detourer_sujet_intelligent(
        Image.fromarray(rgb, mode="RGB"),
        nature_sujet="personnage_cartoon_2d",
        medium="dessin_2d_plat",
        keep_accessories=True,
    )
    assert info["ok"] is True
    assert "birefnet-general" in seen_models
    out_arr = np.asarray(out_im)
    # Accessoire proche conservé
    assert float((out_arr[56:64, 120:136, 3] > 180).mean()) == 1.0
    # Bandeau texte périphérique supprimé
    assert int((out_arr[242:254, 20:236, 3] > 0).sum()) == 0


def test_livraison_organisee_keeps_reference_clean_from_intermediates(tmp_path: Path):
    run = tmp_path / "run_rekkit"
    work = run / "work"
    work.mkdir(parents=True)
    for sub in ("_essais_face3d", "_essais_vues", "_vlm_blanc"):
        (work / sub).mkdir(parents=True)
        (run / sub).mkdir(parents=True)

    mesh = work / "run_rekkit_mesh.glb"
    trimesh.creation.icosphere(subdivisions=1).export(mesh)
    final_ref = work / "run_rekkit_reference.png"
    final_ref.write_bytes(b"final hero reference")

    user_photo = work / "1795131727458_source.jpeg"
    refs_dir = run / "references"
    refs_dir.mkdir(parents=True)
    (refs_dir / "1795131727458_source.jpeg").write_bytes(b"user jpeg source")

    intermediates = [
        work / "run_rekkit_anat_face_3d.png",
        work / "_essais_face3d" / "run_rekkit_anat_face3d_try0_reference.png",
        work / "_essais_vues" / "run_rekkit_anat_profil_90_try0_reference.png",
        work / "_vlm_blanc" / "cand_run_rekkit_blanc.png",
        work / "cand_123.png",
        work / "shot_blanc.png",
        work / "run_rekkit_reference_mvstrip.png",
        run / "_essais_face3d" / "orphan_try0_reference.png",
    ]
    for p in intermediates:
        p.write_bytes(b"work junk")

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("AURORA_GARDER_TRAVAIL", "1")
        res = lo.organiser(run, "run_rekkit", final_mesh=str(mesh), front_reference=str(final_ref))

    assert res["ok"] is True, res
    ref_names = {p.name for p in (run / "reference").iterdir()}
    assert ref_names == {"face.png", "1795131727458_source.jpeg"}
    for bad_prefix_or_part in ("anat_", "cand_", "_blanc.png", "_try", "mvstrip"):
        assert not any(bad_prefix_or_part in n for n in ref_names), ref_names
    assert not any((run / "reference").iterdir() if False else [p for p in (run / "reference").iterdir() if p.is_dir()])


def test_pipeline_single_photo_semantic_style_kind_and_monoview_hero_skip(tmp_path: Path, monkeypatch):
    photo_p = _make_flat_cartoon_with_scarf_and_star(tmp_path / "cartoon_input.png", size=384)
    fake_sem = {
        "nature_sujet": "personnage_cartoon_2d",
        "medium_origine": "dessin_2d_plat",
        "cible_rendu": "animatique",
        "mode_intention": "fidelite_stricte",
        "modifications_demandees": "",
        "profil_facial_type": "visage_plat",
        "attributs_verrouilles_en": ["red knotted scarf", "orange star on right cheek"],
        "source": "vlm",
    }

    import lecture_demande
    import universal_style_engine

    monkeypatch.setattr(
        lecture_demande,
        "lire_demande",
        lambda p_in: {
            "source": "llm",
            "demande": p_in,
            "sujet": "le sujet de la photo fournie",
            "sujet_en": "the subject in the provided photo",
            "mouvement": "",
            "exemplaires": 1,
            "corps_articule": False,
        },
    )
    monkeypatch.setattr(universal_style_engine, "_query_local_llm_style_axes", lambda *a, **k: None)
    monkeypatch.setenv("AURORA_STYLE_LLM_ENRICH", "0")

    monkeypatch.setattr(pr, "analyser_semantique_photo_3d", lambda *a, **k: dict(fake_sem))
    monkeypatch.setattr(pr, "rectify_photo_for_3d", lambda src, dst, **k: (
        Image.open(src).save(dst, format="PNG") or {"ok": True, "rgba": dst, "mesures_avant": {}, "mesures_apres": {}, "detourage": {"ok": False}}
    ))
    monkeypatch.setattr(av3d, "analyser_anatomie_et_vue_sujet", lambda *a, **k: {
        "est_cartoon_2d_plat": True,
        "angle_vue_ancre": "face",
        "pose_non_canonique_ou_triche_2d": False,
        "profil_facial_type": "visage_plat",
        "accessoires_et_marques_en": "red knotted scarf, orange star on right cheek",
        "necessite_normalisation_3d": True,
    })

    mv_calls: list[int] = []
    monkeypatch.setattr(av3d, "generer_multivues_anatomiques_3d", lambda *a, **k: mv_calls.append(1) or {"ok": True, "extra_views": []})
    monkeypatch.setattr(av3d, "synthetiser_face_3d_canonique", lambda ancres, anat, out_dir, stem, **k: (
        av3d.volumiser_reference_2d_fidele(ancres[0], Path(out_dir) / f"{stem}_face_3d.png")
    ) and {
        "ok": True,
        "face_3d_png": str(Path(out_dir) / f"{stem}_face_3d.png"),
        "y_range": [40, 980],
        "verdict": {"ok": True, "mode": "fidelite_stricte_lumo_2d"},
    })

    monkeypatch.setattr(pipe, "_assurer_comfyui", lambda **k: True)
    monkeypatch.setattr(pipe, "_free_gpu_before_shape", lambda *a, **k: None)
    monkeypatch.setattr(pipe, "trellis_is_available", lambda: True)
    # Le moteur vérifie maintenant sa disponibilité dans l'interpréteur qui l'exécutera (torch, CUDA) avant de le
    # lancer : comme le moteur lui-même (fake_run_neural plus bas), cette sonde est simulée ici.
    monkeypatch.setattr(pipe, "neural_engine_readiness", lambda engine: {"available": True, "engine": engine, "error": None})
    monkeypatch.setattr(pipe, "route_pipeline", lambda *a, **k: {"pipeline": "ai_generation"})
    monkeypatch.setattr(pipe, "_record_pipeline_dispatch", lambda *a, **k: None)
    monkeypatch.setattr(pipe, "extract_kind", lambda p: {"kind": "generic", "confidence": 0.1, "matched_pattern": None})
    monkeypatch.setattr(pipe, "refine_subject_kind", lambda p, k, m=None: {"kind": k, "changed": False})

    captured_env: list[dict] = []

    def fake_run_neural(cmd, **kwargs):
        captured_env.append(dict(kwargs.get("env") or {}))
        out_glb = Path(cmd[3])
        out_glb.parent.mkdir(parents=True, exist_ok=True)
        m = trimesh.creation.box(extents=[0.4, 0.8, 0.35])
        # UV projetées (non dégénérées) : des UV toutes nulles donnent une densité de texels sans sens, et les
        # étapes de texture en aval rendent alors des vues de contrôle à la résolution maximale.
        etendue = np.ptp(m.vertices[:, :2], axis=0)
        m.visual = trimesh.visual.TextureVisuals(
            uv=((m.vertices[:, :2] - m.vertices[:, :2].min(axis=0)) / etendue).astype(np.float32),
            material=trimesh.visual.material.PBRMaterial(baseColorTexture=Image.new("RGB", (64, 64), (240, 240, 240))),
        )
        m.export(str(out_glb))
        res = {"ok": True, "out_glb": str(out_glb), "faces": len(m.faces), "verts": len(m.vertices), "peak_vram_gb": 2.0, "quality": "1024_cascade"}
        return types.SimpleNamespace(returncode=0, stdout="AURORA_TRELLIS_RESULT:" + json.dumps(res) + "\n", stderr="")

    monkeypatch.setattr(pipe, "run_neural_process", fake_run_neural)
    monkeypatch.setattr(pipe, "auto_rescue", lambda mp, fr, pr, rd: {
        "ok": True, "initial_score": 90, "final_score": 92, "score_delta": 2, "final_mesh": str(mp), "audit_trail": [],
    })
    monkeypatch.setattr(pipe, "run_final_acceptance", lambda *a, **k: {
        "ok": True, "acceptance_ok": True, "engineer_grade": 94, "threshold": 80, "hard_failures": [], "suggested_fixes": [],
    })
    import perfection_gate
    monkeypatch.setattr(perfection_gate, "porte", lambda *a, **k: {"parfait": True, "score": 96, "defauts": []})
    monkeypatch.setattr(pipe, "_a_de_la_couleur", lambda *a, **k: True)
    monkeypatch.setattr(pipe, "_a_une_texture_image", lambda *a, **k: True)

    monkeypatch.setenv("AURORA_LOG_DISQUE", "0")
    monkeypatch.setenv("AURORA_MESHY", "0")
    monkeypatch.setenv("AURORA_SCENE_ORCH", "0")
    monkeypatch.setenv("AURORA_ANATOMIE_3D", "1")
    monkeypatch.setenv("AURORA_TRELLIS2_MONOVIEW_HERO", "1")
    monkeypatch.setenv("AURORA_GEOMETRIE", "0")
    monkeypatch.setenv("AURORA_MATERIAL_INTEL", "0")
    monkeypatch.setenv("AURORA_ORGANISER", "1")
    # Ce test porte sur la lecture de la photo et le routage, pas sur la qualité : le maillage du moteur simulé est
    # une boîte. Le juge mesuré, qui décide désormais de la livraison, mesure et rapporte sans décider (« avis »),
    # comme la porte de perfection simulée plus haut.
    monkeypatch.setenv("AURORA_JUGE_MESURE", "avis")

    res = pipe._run_pipeline_core(
        "reproduire fidelement le sujet de la photo fournie",
        "run_sem",
        output_dir=tmp_path / "run_sem" / "work",
        images=[str(photo_p)],
        force=True,
        animation="off",
    )
    assert res["ok"] is True, {k: res.get(k) for k in ("error", "error_code", "stage", "controles_manques")}
    assert res.get("kind") == "character"
    assert mv_calls == []  # 0 gaspillage de 60 min quand MONOVIEW_HERO=1
    assert captured_env and captured_env[0].get("AURORA_ROUGHNESS_FLOOR") == "0.72"
    anat_audits = [a for a in (res.get("audit_trail") or []) if a.get("stage") == "anatomie_vues_3d"]
    assert anat_audits and anat_audits[0].get("multiview_skipped_monoview_hero") is True


def test_semantic_analyzer_and_targeted_modification_flux_path(tmp_path: Path, monkeypatch):
    import vlm_judge

    # Photo portrait ratio 462x680 non carré
    ref_p = tmp_path / "portrait_462x680.png"
    base_im = Image.open(_make_flat_cartoon_with_scarf_and_star(tmp_path / "sq.png", size=462)).resize((462, 680))
    base_im.save(ref_p)

    # Fallback heuristique sans Ollama : fidélité stricte vs modification ciblée
    monkeypatch.delenv("AURORA_VLM_MOCK", raising=False)
    monkeypatch.setenv("AURORA_OLLAMA_URL", "http://127.0.0.1:19")  # port fermé -> repli déterministe rapide
    sem_fid = pr.analyser_semantique_photo_3d(ref_p, prompt="reproduire fidelement le sujet de la photo fournie", unload_vlm=False)
    assert sem_fid["source"] == "heuristique"
    assert sem_fid["medium_origine"] == "dessin_2d_plat"
    assert sem_fid["cible_rendu"] == "animatique"
    assert sem_fid["mode_intention"] == "fidelite_stricte"

    sem_mod = pr.analyser_semantique_photo_3d(ref_p, prompt="ajoute une couronne doree sur sa tete", unload_vlm=False)
    assert sem_mod["mode_intention"] == "modification_ciblee"
    assert "couronne" in sem_mod["modifications_demandees"]

    # Mode modification ciblée : préservation du ratio d'aspect + attributs verrouillés + modifs + détourage intelligent
    w_out, h_out = av3d._compute_aspect_preserving_dims(ref_p)
    assert w_out % 64 == 0 and h_out % 64 == 0
    assert h_out > w_out  # portrait préservé (jamais écrasé en paysage ou carré strict)

    synth_calls: list[dict] = []
    out_cand = tmp_path / "cand_mod.png"
    base_im.convert("RGB").save(out_cand)
    monkeypatch.setattr(av3d, "assurer_comfyui", lambda **k: True)
    monkeypatch.setattr(av3d, "decharger_ollama_vram", lambda *a, **k: 0)
    monkeypatch.setattr(av3d, "liberer_comfyui_vram", lambda *a, **k: True)
    monkeypatch.setattr(
        av3d,
        "_executer_flux_synth",
        lambda prompt, run_id, **kw: synth_calls.append({"prompt": prompt, **kw}) or {"ok": True, "reference_path": str(out_cand)},
    )
    monkeypatch.setattr(
        vlm_judge,
        "ask_vlm",
        lambda *a, **k: {
            "meme_personnage": True,
            "vraie_vue_de_face_0_deg": True,
            "deux_bras_apose_separes": True,
            "pas_appendice_dorsal_sur_flanc": True,
            "volume_3d_plein_corps_entier": True,
        },
    )
    monkeypatch.setattr(av3d, "_score_fidelite_chromatique_et_forme", lambda *a, **k: {"score": 0.9})

    res_mod = av3d.synthetiser_face_3d_canonique(
        [str(ref_p)],
        {
            "est_cartoon_2d_plat": True,
            "angle_vue_ancre": "face",
            "pose_non_canonique_ou_triche_2d": False,
            "profil_facial_type": "visage_plat",
            "accessoires_et_marques_en": "red knotted scarf, orange cheek star",
        },
        tmp_path / "mod_out",
        "mod",
        mode_intention="modification_ciblee",
        semantique={
            "mode_intention": "modification_ciblee",
            "modifications_demandees": "add a golden crown on top of head",
            "attributs_verrouilles_en": ["white ears", "red knotted scarf", "orange cheek star"],
            "medium_origine": "dessin_2d_plat",
            "nature_sujet": "personnage_cartoon_2d",
        },
    )
    assert res_mod["ok"] is True
    assert len(synth_calls) == 1
    assert synth_calls[0]["width"] == w_out and synth_calls[0]["height"] == h_out
    assert "add a golden crown on top of head" in synth_calls[0]["prompt"]
    assert "red knotted scarf" in synth_calls[0]["prompt"]
    for w_cloth in av3d._NO_CLOTHING_WORDS:
        assert w_cloth not in synth_calls[0]["negative_prompt"].lower()


def test_deflouter_generatif_semantique_skip_sharp_and_restore_blurry(tmp_path: Path, monkeypatch) -> None:
    """Vérifie le bypass sur photo déjà nette, la chaîne sans ReferenceLatent et la validation IoU+chroma+netteté."""
    import anatomie_vues_3d as av3d
    import flux_reference_synth as frs
    import photo_rectifier as pr

    # Workflow check : anchor_conditioning=False conserve VAEEncode ("52") mais détache ReferenceLatent ("53"/"54")
    wf = frs.build_workflow(
        "deblur test",
        width=896,
        height=896,
        steps=20,
        seed=42,
        reference_comfy_name="blur_in.png",
        reference_denoise=0.54,
        use_source_latent=True,
        cfg_scale=3.2,
        anchor_conditioning=False,
    )
    assert wf["31"]["inputs"]["latent_image"] == ["52", 0]
    assert wf["26"]["inputs"]["positive"] == ["6", 0]
    assert wf["26"]["inputs"]["negative"] == ["33", 0]
    assert "53" not in wf and "54" not in wf

    # Construction d'un sujet synthétique net (bandes rouge/blanche/bleue centrées sur transparent) puis version floutée
    sz = 512
    crisp_rgba = np.zeros((sz, sz, 4), dtype=np.uint8)
    crisp_rgba[110:230, 156:356] = [210, 40, 40, 255]
    crisp_rgba[230:274, 156:356] = [235, 235, 235, 255]
    crisp_rgba[274:402, 156:356] = [30, 140, 225, 255]

    white_blur = np.full((sz, sz, 3), 255, dtype=np.uint8)
    m_crisp = crisp_rgba[..., 3] > 127
    white_blur[m_crisp] = crisp_rgba[..., :3][m_crisp]
    white_blur = cv2.GaussianBlur(white_blur, (21, 21), 4.5)
    blur_alpha = cv2.GaussianBlur(crisp_rgba[..., 3], (21, 21), 4.5)
    blurry_rgba = np.dstack([white_blur, blur_alpha])

    # Cas 1 : image déjà nette -> skip sans appel FLUX
    called: list[dict] = []
    monkeypatch.setattr(av3d, "assurer_comfyui", lambda delai_s=15.0: True)
    monkeypatch.setattr(av3d, "decharger_ollama_vram", lambda: None)
    monkeypatch.setattr(av3d, "liberer_comfyui_vram", lambda: None)
    monkeypatch.setattr(frs, "synth", lambda *a, **k: called.append({"args": a, **k}) or {"ok": False})

    out_skip, info_skip = pr.deflouter_generatif_semantique(
        crisp_rgba,
        {"edge_width_p50_px": 1.75, "flou_optique_defocus": False, "flou_mouvement": False},
        work_dir=tmp_path / "skip_w",
    )
    assert info_skip["applique"] is False and info_skip["raison"] == "deja_net"
    assert len(called) == 0
    assert out_skip.shape == crisp_rgba.shape

    # Cas 2 : flou sévère -> déclenche FLUX avec anchor_conditioning=False, palette détectée, et valide IoU + chroma + netteté
    cand_white_path = tmp_path / "cand_sharp.png"
    cand_rgb = np.full((sz, sz, 3), 255, dtype=np.uint8)
    cand_rgb[m_crisp] = crisp_rgba[..., :3][m_crisp]
    Image.fromarray(cand_rgb, mode="RGB").save(cand_white_path)

    def _fake_synth(positif, run_id_try, **kw):
        called.append({"positif": positif, **kw})
        return {"ok": True, "reference_path": str(cand_white_path)}

    def _fake_detour(im, **kw):
        rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)
        fg = rgb.min(axis=2) < 245
        a = np.where(fg, 255, 0).astype(np.uint8)
        return Image.fromarray(np.dstack([rgb, a]), mode="RGBA"), {"ok": True, "modele": "mock"}

    monkeypatch.setattr(frs, "synth", _fake_synth)
    monkeypatch.setattr(pr, "detourer_sujet_intelligent", _fake_detour)

    out_ok, info_ok = pr.deflouter_generatif_semantique(
        blurry_rgba,
        {"edge_width_p50_px": 5.4, "flou_optique_defocus": True, "flou_mouvement": False},
        semantic_info={
            "sujet_desc_en": "Two-tone red and blue geometric sculpture",
            "attributs_verrouilles_en": ["red top block", "blue bottom block"],
        },
        work_dir=tmp_path / "run_w",
    )
    assert info_ok["applique"] is True
    assert len(called) == 1
    assert called[0]["anchor_conditioning"] is False
    assert called[0]["use_source_latent"] is True
    assert float(called[0]["cfg_scale"]) == pytest.approx(3.2)
    assert "red" in called[0]["positif"] and "blue" in called[0]["positif"]
    assert float(info_ok["conservation_chromatique"]) >= 0.85
    assert max(float(info_ok["iou_shape"]), float(info_ok["iou_canvas"])) >= 0.84
    assert float(info_ok["edge_width_apres_px"]) < 2.5
    assert out_ok.shape[:2] == (sz, sz)


def test_proteger_achromatique_contre_saignement_lab_preserves_l_damps_bleed(tmp_path: Path) -> None:
    """Loi CIE Lab anti-saignement : L* (ombrage 3D) préservé sur zones blanches, débordement a*/b* amorti."""
    import anatomie_vues_3d as av3d

    h, w = 240, 240
    ref_rgba = np.zeros((h, w, 4), dtype=np.uint8)
    # Sujet centré : moitié haute achromatique claire [242,242,242], moitié basse cyan saturé [20, 190, 210]
    ref_rgba[30:130, 50:190] = [242, 242, 242, 255]
    ref_rgba[130:210, 50:190] = [20, 190, 210, 255]

    cand_rgba = ref_rgba.copy()
    # Sur zone blanche [30:130] : ombrage 3D + fort saignement cyan (delta_ab > 35 > 24)
    cand_rgba[30:130, 50:190] = [95, 225, 225, 255]

    ref_p = tmp_path / "ref.png"
    cand_p = tmp_path / "cand.png"
    out_p = tmp_path / "out.png"
    Image.fromarray(ref_rgba, mode="RGBA").save(ref_p)
    Image.fromarray(cand_rgba, mode="RGBA").save(cand_p)

    cand_lab_before = cv2.cvtColor(cand_rgba[..., :3], cv2.COLOR_RGB2LAB).astype(np.float32)
    stats = av3d._proteger_achromatique_contre_saignement_lab(cand_p, ref_p, out_p)
    assert stats["applied"] is True
    assert stats["fixed_pixels"] >= 5000

    out_arr = np.asarray(Image.open(out_p).convert("RGBA"), dtype=np.uint8)
    out_lab = cv2.cvtColor(out_arr[..., :3], cv2.COLOR_RGB2LAB).astype(np.float32)

    # 1. L* (ombrage 3D sur la zone achromatique) reste fidèle au candidat FLUX
    l_diff = np.abs(out_lab[40:120, 60:180, 0] - cand_lab_before[40:120, 60:180, 0]).mean()
    assert l_diff <= 6.0

    # 2. Chroma parasite C* sur la zone blanche s'effondre drastiquement vs candidat saignant
    c_before = np.hypot(cand_lab_before[40:120, 60:180, 1] - 128.0, cand_lab_before[40:120, 60:180, 2] - 128.0).mean()
    c_after = np.hypot(out_lab[40:120, 60:180, 1] - 128.0, out_lab[40:120, 60:180, 2] - 128.0).mean()
    assert c_after < 0.40 * c_before

    # 3. Zone saturée d'origine (bande cyan) intacte
    c_cyan_after = np.hypot(out_lab[140:200, 60:180, 1] - 128.0, out_lab[140:200, 60:180, 2] - 128.0).mean()
    assert c_cyan_after >= 35.0
