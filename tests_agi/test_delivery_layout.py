import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import trimesh


def test_delivered_model_contains_meshes_not_reference_or_preview_photos(tmp_path,monkeypatch):
    services=Path(__file__).resolve().parents[1]/'application/python-services'
    monkeypatch.syspath_prepend(str(services))
    spec=importlib.util.spec_from_file_location('delivery_layout',services/'livraison_organisee.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    root=tmp_path/'run';work=root/'work';work.mkdir(parents=True)
    mesh=work/'run_mesh.glb';trimesh.creation.icosphere(subdivisions=1).export(mesh)
    reference=work/'run_reference.png';reference.write_bytes(b'reference fixture')
    (root/'run_GEOMETRIE.png').write_bytes(b'preview fixture')
    result=module.organiser(root,'run',final_mesh=str(mesh),front_reference=str(reference))
    assert result['ok'],result
    assert (root/'reference/face.png').exists()
    assert (root/'apercus/GEOMETRIE.png').exists()
    assert (root/'modele/modele_couleurs.glb').exists()
    assert (root/'modele/modele_geometrie.glb').exists()
    assert not list((root/'modele').glob('*.png'))
    assert not (root/'mouvement').exists()
    assert not (root/'motion').exists()
    assert not (root/'audits').exists()
    assert not (root/'travail').exists()
    assert 'mouvement/' not in (root/'LISEZMOI.txt').read_text(encoding='utf-8')


class DeliveryIdentityCleanupTests(unittest.TestCase):
    def setUp(self):
        self.services = str(Path(__file__).resolve().parents[1] / "application" / "python-services")
        if self.services not in sys.path:
            sys.path.insert(0, self.services)
        import livraison_organisee
        self.module = livraison_organisee

    def test_rejected_identity_attempts_go_to_travail_not_reference_and_board_is_exposed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "run"
            work = root / "work"
            journal = root / "journal"
            juge_dir = work / "run_identite_1_reference_juge_identite"
            work.mkdir(parents=True)
            journal.mkdir(parents=True)
            juge_dir.mkdir(parents=True)

            mesh = work / "run_mesh.glb"
            trimesh.creation.icosphere(subdivisions=1).export(mesh)
            final_ref = work / "run_reference.png"
            final_ref.write_bytes(b"final reference")

            # Intermediate/rejected files that must NEVER pollute reference/
            rejected = [
                work / "run_identite_1_reference.png",
                work / "run_identite_2_reference.png",
                work / "run_identite_solo_0_1_reference.png",
                work / "run_sujet_0_accepte.png",
                work / "run_ancre_1_reference.png",
                work / "run_reference_sur_blanc.png",
                work / "img_photo1_rectifiee.png",
                work / "run_front_synth_reference.png",
                work / "run_front_seed_reference.png",
                juge_dir / "run_char0_reference.png",
            ]
            for path in rejected:
                path.write_bytes(b"intermediate")

            board = journal / "planche_identite.png"
            board.write_bytes(b"board png")

            with mock.patch.dict(os.environ, {"AURORA_GARDER_TRAVAIL": "1"}):
                result = self.module.organiser(root, "run", final_mesh=str(mesh), front_reference=str(final_ref))

            self.assertTrue(result["ok"], result)
            ref_files = {p.name for p in (root / "reference").iterdir()}
            self.assertEqual(ref_files, {"face.png"})
            self.assertEqual((root / "reference" / "face.png").read_bytes(), b"final reference")

            travail_files = {p.name for p in (root / "travail").iterdir()}
            for path in rejected:
                self.assertIn(path.name, travail_files)
                self.assertNotIn(path.name, ref_files)

            self.assertTrue((root / "journal" / "planche_identite.png").is_file())
            self.assertTrue((root / "apercus" / "planche_identite.png").is_file())
            self.assertEqual(result["livraison"].get("planche_identite"), str(root / "journal" / "planche_identite.png"))


if __name__ == "__main__":
    unittest.main()
