#!/usr/bin/env python3
"""Unit tests for clean 3D delivery layout (livraison_organisee.py) and disk hygiene (hygiene_disque.py)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import trimesh

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_DIR = REPO_ROOT / "application"
SERVICES_DIR = APP_DIR / "python-services"
for _p in (str(SERVICES_DIR), str(APP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import hygiene_disque  # noqa: E402
import livraison_organisee  # noqa: E402
import three_d_library  # noqa: E402


def _write_glb(path: Path, *, animated: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    trimesh.creation.icosphere(subdivisions=1).export(path)
    if animated:
        import glb_io

        doc, blob = glb_io.load(path)
        doc["animations"] = [{"name": "Walk", "channels": [], "samplers": []}]
        glb_io.save(path, doc, blob)


class TestCleanDeliveryTree(unittest.TestCase):
    """Verify conditional mouvement/, unified journal/, clean apercus/ names, and default draft purge."""

    def test_static_run_has_no_empty_mouvement_no_audits_no_verif_duplicates_and_purges_drafts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mon_run"
            work = root / "work"
            audits = root / "audits"
            journal = root / "journal"
            verifs = journal / "verifications"
            mouv = root / "mouvement"
            motion = root / "motion"
            rescue = root / "rescue"
            rescue_extra = root / "rescue_retry"
            essais = root / "_essais_face3d"

            for d in (work, audits, verifs, mouv, motion, rescue, rescue_extra, essais):
                d.mkdir(parents=True, exist_ok=True)

            raw_glb = work / "mon_run_mesh.glb"
            _write_glb(raw_glb)
            (work / "mon_run.ply").write_bytes(b"ply\nformat ascii 1.0\n")
            (rescue / "rejected.glb").write_bytes(b"junk")
            (rescue_extra / "temp.bin").write_bytes(b"junk")
            (essais / "try0.png").write_bytes(b"try0")

            ref_final = work / "mon_run_reference.png"
            ref_final.write_bytes(b"clean reference")
            (work / "mon_run_anat_face.png").write_bytes(b"draft anat")
            (work / "cand_2.png").write_bytes(b"draft cand")
            (work / "mon_run_blanc.png").write_bytes(b"draft blanc")
            (work / "mon_run_try1_reference.png").write_bytes(b"draft try")

            (root / "mon_run_prompt.txt").write_text("un chat stylise", encoding="utf-8")
            (root / "mon_run_GEOMETRIE.png").write_bytes(b"geom clay")
            (audits / "final_manifest.json").write_text(
                json.dumps({"schema": "aurora.3d.final_manifest.v1", "session_id": "s1", "prompt": "un chat stylise"}),
                encoding="utf-8",
            )
            (audits / "manifest.json").write_text(
                json.dumps({"session_id": "s1", "run_id": "mon_run"}),
                encoding="utf-8",
            )
            (journal / "audit.json").write_text(
                json.dumps({"audit": [{"stage": "lecture_demande", "demande": "un chat stylise"}]}),
                encoding="utf-8",
            )
            (journal / "apps_utilisees.json").write_text(json.dumps({"apps": ["blender"]}), encoding="utf-8")
            (verifs / "mon_run_mesh_vue270.png").write_bytes(b"png face")
            (verifs / "mon_run_mesh_vue000.png").write_bytes(b"png droite")
            (verifs / "mon_run_mesh_vue090.png").write_bytes(b"png dos")
            (verifs / "mon_run_mesh_vue180.png").write_bytes(b"png gauche")
            (verifs / "livrable_mesures.json").write_text(json.dumps({"sommets": 42}), encoding="utf-8")

            env_clean = {
                k: v
                for k, v in os.environ.items()
                if k not in ("AURORA_KEEP_WORK", "AURORA_GARDER_TRAVAIL")
            }
            with mock.patch.dict(os.environ, env_clean, clear=True):
                res = livraison_organisee.organiser(
                    root,
                    "mon_run",
                    final_mesh=str(raw_glb),
                    front_reference=str(ref_final),
                )

            self.assertTrue(res["ok"], res)
            self.assertFalse(res["avec_mouvement"])
            self.assertNotIn("mouvement/", res["arborescence"])

            # Aucun dossier vide ni doublon
            self.assertFalse((root / "mouvement").exists())
            self.assertFalse((root / "motion").exists())
            self.assertFalse((root / "audits").exists())
            self.assertFalse((root / "travail").exists())
            self.assertFalse((root / "work").exists())
            self.assertFalse((root / "rescue").exists())
            self.assertFalse((root / "rescue_retry").exists())
            self.assertFalse((root / "_essais_face3d").exists())
            self.assertFalse((root / "journal" / "verifications").exists())
            self.assertFalse((root / "mon_run_mesh.glb").exists())

            # modele/ propre
            self.assertTrue((root / "modele" / "modele_couleurs.glb").is_file())
            self.assertTrue((root / "modele" / "modele_geometrie.glb").is_file())
            self.assertEqual(list((root / "modele").glob("*.png")), [])

            # apercus/ avec noms clairs sans doublons verifications/
            ap_names = {p.name for p in (root / "apercus").iterdir()}
            self.assertEqual(
                ap_names,
                {"vue_face.png", "vue_droite.png", "vue_dos.png", "vue_gauche.png", "GEOMETRIE.png"},
            )
            self.assertEqual((root / "apercus" / "vue_face.png").read_bytes(), b"png face")
            self.assertEqual((root / "apercus" / "vue_dos.png").read_bytes(), b"png dos")

            # reference/ sans aucun brouillon
            ref_names = {p.name for p in (root / "reference").iterdir()}
            self.assertEqual(ref_names, {"face.png"})

            # journal/ unifie
            self.assertTrue((root / "journal" / "rapport_final.json").is_file())
            self.assertTrue((root / "journal" / "rapport.json").is_file())
            self.assertFalse((root / "journal" / "manifest.json").exists())
            self.assertFalse((root / "journal" / "apps_utilisees.json").exists())
            rapport = json.loads((root / "journal" / "rapport.json").read_text(encoding="utf-8"))
            self.assertEqual(rapport["manifest"]["session_id"], "s1")
            self.assertEqual(rapport["apps_utilisees"]["apps"], ["blender"])
            self.assertIn("livrable_mesures", rapport["mesures"])

            # LISEZMOI dynamique
            lisezmoi = (root / "LISEZMOI.txt").read_text(encoding="utf-8")
            self.assertNotIn("mouvement/", lisezmoi)
            self.assertNotIn("travail/", lisezmoi)
            self.assertIn("modele/", lisezmoi)
            self.assertIn("apercus/", lisezmoi)

    def test_animated_run_keeps_mouvement_and_removes_motion_alias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "anim_run"
            work = root / "work"
            work.mkdir(parents=True)

            static_glb = work / "anim_run_mesh.glb"
            rigged_glb = work / "anim_run_rigged.glb"
            _write_glb(static_glb, animated=False)
            _write_glb(rigged_glb, animated=True)
            (root / "anim_run_MOUVEMENT_GEOMETRIE.png").write_bytes(b"motion clay")
            (root / "walk.bvh").write_text("HIERARCHY\n", encoding="utf-8")

            res = livraison_organisee.organiser(
                root,
                "anim_run",
                final_mesh=str(static_glb),
                rigged_mesh=str(rigged_glb),
            )
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["avec_mouvement"])
            self.assertIn("mouvement/", res["arborescence"])
            self.assertTrue((root / "mouvement" / "mouvement_couleurs.glb").is_file())
            self.assertTrue((root / "mouvement" / "mouvement_geometrie.glb").is_file())
            self.assertTrue((root / "mouvement" / "walk.bvh").is_file())
            self.assertFalse((root / "motion").exists())
            self.assertTrue((root / "apercus" / "MOUVEMENT_GEOMETRIE.png").is_file())
            self.assertIn("mouvement/", (root / "LISEZMOI.txt").read_text(encoding="utf-8"))

    def test_aurora_keep_work_preserves_travail_when_set_to_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "keep_run"
            work = root / "work"
            work.mkdir(parents=True)
            mesh = work / "keep_run_mesh.glb"
            _write_glb(mesh)
            (work / "scratch_keep.ply").write_bytes(b"ply")

            with mock.patch.dict(os.environ, {"AURORA_KEEP_WORK": "1"}):
                res = livraison_organisee.organiser(root, "keep_run", final_mesh=str(mesh))

            self.assertTrue(res["ok"], res)
            self.assertTrue((root / "travail" / "scratch_keep.ply").is_file())
            self.assertIn("travail/", res["arborescence"])
            self.assertIn("travail/", (root / "LISEZMOI.txt").read_text(encoding="utf-8"))

    def test_three_d_library_reads_unified_rapport_and_vue_face(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "3d"
            run = root / "conversations" / "robot_run1" / "run1"
            _write_glb(run / "modele" / "modele_couleurs.glb")
            _write_glb(run / "modele" / "modele_geometrie.glb")
            (run / "apercus").mkdir(parents=True)
            (run / "apercus" / "vue_face.png").write_bytes(b"\x89PNGface")
            (run / "apercus" / "vue_dos.png").write_bytes(b"\x89PNGdos")
            (run / "journal").mkdir(parents=True)
            (run / "journal" / "rapport.json").write_text(
                json.dumps({"audit": [{"stage": "lecture_demande", "demande": "robot articule propre"}]}),
                encoding="utf-8",
            )
            projects = three_d_library.projets_3d([str(root)])
            self.assertEqual(len(projects), 1)
            self.assertEqual(projects[0]["titre"], "robot articule propre")
            self.assertTrue(projects[0]["vignette"].endswith("/apercus/vue_face.png"))


class TestHygieneDisque(unittest.TestCase):
    """Verify safe temp purge, recent run protection, weights/outputs preservation, and no-leak guards."""

    @staticmethod
    def _set_old(path: Path, age_seconds: float = 3600.0) -> None:
        old_ts = time.time() - age_seconds
        if path.is_dir():
            for child in path.rglob("*"):
                os.utime(child, (old_ts, old_ts))
        os.utime(path, (old_ts, old_ts))

    def test_nettoyer_temporaires_purges_expired_and_protects_active_weights_outputs_and_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            tmp_dir = base / "sys_tmp"
            ws_dir = base / "ws"
            home_dir = base / "home"
            tmp_dir.mkdir()
            home_dir.mkdir()

            # 1) /tmp orphans vs recent vs live daemon logs
            old_blender = tmp_dir / "blender_old123"
            old_blender.mkdir()
            (old_blender / "tmp.blend").write_bytes(b"b" * 1024)
            self._set_old(old_blender, 3600)

            old_py = tmp_dir / "aurora_old_script.py"
            old_py.write_text("print(1)\n", encoding="utf-8", newline="\n")   # 9 octets sur tout système
            self._set_old(old_py, 3600)

            recent_aurora = tmp_dir / "aurora_active_job"
            recent_aurora.mkdir()
            (recent_aurora / "live.txt").write_text("running", encoding="utf-8")

            daemon_dir = tmp_dir / "auroraia"
            daemon_dir.mkdir()
            bridge_log = daemon_dir / "bridge.log"
            bridge_log.write_text("daemon log", encoding="utf-8")
            self._set_old(bridge_log, 3600)

            unrelated_dir = tmp_dir / "system_socket_dir"
            unrelated_dir.mkdir()
            self._set_old(unrelated_dir, 3600)

            # 2) ComfyUI input / output / weights & _envois
            comfy_in = ws_dir / "modele" / "comfyui" / "input"
            comfy_out = ws_dir / "modele" / "comfyui" / "output"
            comfy_models = ws_dir / "modele" / "comfyui" / "models" / "unet"
            envois = ws_dir / ".aurora" / "identite" / "_envois"
            final_out = ws_dir / "application" / "output" / "3d"
            for d in (comfy_in, comfy_out, comfy_models, envois, final_out, comfy_out / "aurora_training"):
                d.mkdir(parents=True)

            old_in = comfy_in / "old_ref.png"
            old_in.write_bytes(b"i" * 2048)
            self._set_old(old_in, 3600)

            recent_in = comfy_in / "active_ref.png"
            recent_in.write_bytes(b"i" * 512)

            old_out = comfy_out / "aurora_run_00001_.png"
            old_out.write_bytes(b"o" * 4096)
            self._set_old(old_out, 3600)

            recent_out = comfy_out / "aurora_recent_00001_.png"
            recent_out.write_bytes(b"o" * 512)

            training_img = comfy_out / "aurora_training" / "train.png"
            training_img.write_bytes(b"t" * 512)
            self._set_old(training_img, 3600)

            weight_file = comfy_models / "flux2.safetensors"
            weight_file.write_bytes(b"w" * 4096)
            self._set_old(weight_file, 86400)

            deliverable = final_out / "final_model.glb"
            deliverable.write_bytes(b"g" * 2048)
            self._set_old(deliverable, 86400)

            old_envoi = envois / "old_ancre.png"
            old_envoi.write_bytes(b"e" * 1024)
            self._set_old(old_envoi, 3600)

            recent_envoi = envois / "active_ancre.png"
            recent_envoi.write_bytes(b"e" * 256)

            # 3) Root files (reported only, NEVER blindly wiped)
            ws_png = ws_dir / "AVANT_APRES.png"
            ws_png.write_bytes(b"rootimg")
            home_py = home_dir / "custom_tool.py"
            home_py.write_text("# user script\n", encoding="utf-8")

            dry = hygiene_disque.nettoyer_temporaires_run(
                max_age_minutes=30,
                dry_run=True,
                temp_root=tmp_dir,
                workspace_root=ws_dir,
                home_root=home_dir,
            )
            self.assertTrue(dry["ok"])
            self.assertEqual(dry["bytes_freed"], 1024 + len("print(1)\n") + 2048 + 4096 + 1024)
            self.assertTrue(old_blender.exists())
            self.assertTrue(old_out.exists())

            res = hygiene_disque.nettoyer_temporaires_run(
                max_age_minutes=30,
                dry_run=False,
                temp_root=tmp_dir,
                workspace_root=ws_dir,
                home_root=home_dir,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["bytes_freed"], dry["bytes_freed"])

            # Expired temp items deleted
            self.assertFalse(old_blender.exists())
            self.assertFalse(old_py.exists())
            self.assertFalse(old_in.exists())
            self.assertFalse(old_out.exists())
            self.assertFalse(old_envoi.exists())

            # Recent runs, daemon logs, unrelated /tmp, training, weights, outputs & root files preserved
            self.assertTrue(recent_aurora.exists())
            self.assertTrue(bridge_log.exists())
            self.assertTrue(unrelated_dir.exists())
            self.assertTrue(recent_in.exists())
            self.assertTrue(recent_out.exists())
            self.assertTrue(training_img.exists())
            self.assertTrue(weight_file.exists())
            self.assertTrue(deliverable.exists())
            self.assertTrue(recent_envoi.exists())
            self.assertTrue(ws_png.exists())
            self.assertTrue(home_py.exists())

            ws_names = [item["name"] for item in res["racine_audit"]["workspace"]]
            home_names = [item["name"] for item in res["racine_audit"]["home"]]
            self.assertIn("AVANT_APRES.png", ws_names)
            self.assertIn("custom_tool.py", home_names)

    def test_flux_reference_synth_cleans_envois_and_hymotion_cleans_tempdir(self) -> None:
        import flux_reference_synth as frs
        import hymotion_generate as hg
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ref = root / "ref.png"
            Image.new("RGB", (32, 32), (100, 140, 200)).save(ref)
            envois_dir = REPO_ROOT / ".aurora" / "identite" / "_envois"
            before = set(envois_dir.iterdir()) if envois_dir.is_dir() else set()

            # Vérifie que synth(use_source_latent=True) passe bien un chemin (plus un dict !) et nettoie _envois
            uploaded_paths: list[str] = []

            def fake_upload(path, _base):
                uploaded_paths.append(str(path))
                return "uploaded_latent.png"

            with mock.patch.object(frs, "upload_reference_image", fake_upload), \
                 mock.patch.object(frs, "post_prompt", side_effect=RuntimeError("stop-before-gpu")):
                out = frs.synth(
                    "prompt",
                    "test_hygiene_latent_cleanup",
                    output_dir=root / "out",
                    reference_image=ref,
                    use_source_latent=True,
                )
            self.assertFalse(out["ok"])
            self.assertEqual(len(uploaded_paths), 1)
            self.assertTrue(uploaded_paths[0].endswith("test_hygiene_latent_cleanup_source_latent.png"))
            after = set(envois_dir.iterdir()) if envois_dir.is_dir() else set()
            self.assertEqual(after - before, set())

            # Vérifie que hymotion_generate nettoie tmp même si subprocess lève une erreur
            created_tmps: list[Path] = []
            orig_mkdtemp = tempfile.mkdtemp

            def track_mkdtemp(*args, **kwargs):
                p = Path(orig_mkdtemp(*args, **kwargs))
                created_tmps.append(p)
                return str(p)

            with mock.patch.object(hg, "available", return_value=(True, "ok")), \
                 mock.patch.object(hg.tempfile, "mkdtemp", side_effect=track_mkdtemp), \
                 mock.patch.object(hg.subprocess, "run", side_effect=OSError("boom")):
                res = hg.generate("marche", str(root / "hy_out"))
            self.assertFalse(res["ok"])
            self.assertEqual(len(created_tmps), 1)
            self.assertFalse(created_tmps[0].exists())


if __name__ == "__main__":
    unittest.main()
