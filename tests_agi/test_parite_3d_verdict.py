"""Parité des trois parcours 3D : options du pipeline et verdict du juge mesuré.

Le pont HTTP, la ligne de commande (`scripts/aurora 3d`, `aurora_3d_pipeline.py --pretty`, outil MCP natif) et
l'interface rendent le même `juge` (inchangé) et le même résumé de l'étape `raffinage_forme`. Aucun test ne lance
de génération : chaque pipeline est un script factice qui rend un résultat écrit à la main.
"""
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / 'application/python-services'
if str(SERVICES) not in sys.path:
    sys.path.insert(0, str(SERVICES))

import pipeline_delivery  # noqa: E402


def load_module(name, path, loader=None):
    spec = importlib.util.spec_from_file_location(name, path, loader=loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


with patch.dict(sys.modules, {'flask_cors': SimpleNamespace(CORS=lambda app, **kwargs: None)}):
    BRIDGE = load_module('_test_parite_bridge', ROOT / 'application/bridge_server.py')
with patch.dict(sys.modules, {'bridge_server': BRIDGE}), patch.dict(os.environ, {'AURORA_VITE_SUPERVISOR': '0'}):
    VITE = load_module('_test_parite_routes', ROOT / 'application/routes/vite_bp_routes.py')
CLI = load_module('_test_parite_cli', ROOT / 'application/scripts/aurora',
                  loader=importlib.machinery.SourceFileLoader('_test_parite_cli', str(ROOT / 'application/scripts/aurora')))

JUGE = {
    'decide': True, 'verdict': 'refuse', 'regenerable': True, 'controles_manques': 1,
    'resume': 'statique : solidite : ouverture — mesuré 0.031, attendu au plus 0.01',
    'manques': [{'fichier': 'statique', 'exigence': 'solidite', 'cle': 'ouverture', 'libelle': 'ouverture',
                 'statut': 'manque', 'mesure': 0.031, 'seuil': 0.01, 'sens': 'max'}],
    'non_jugees': ['scene_coherente'],
}
RAFFINAGE = {'stage': 'raffinage_forme', 'ok': True, 'adopte': False, 'moteur': 'direct3d_v3',
             'motif': "le juge préfère l'original", 'maillage': '/x.glb', 'candidats': []}
REFUS = {'ok': False, 'schema': 'aurora.pipeline.v1', 'run_id': 'run_current', 'prompt': 'fixture',
         'error': 'juge_mesure: ' + JUGE['resume'], 'juge': JUGE, 'regenerable': True,
         'audit_trail': [{'stage': 'raffinage_forme', 'ok': True, 'adopte': True, 'moteur': 'ancien'},
                         {'stage': 'echelle_reelle', 'ok': True}, RAFFINAGE]}
IMPRIMABLE = {'present': True, 'motif': None, 'stl': '/run/modele/modele_couleurs.imprimable.stl',
              'glb': '/run/modele/modele_couleurs.imprimable.glb',
              'impression': {'solide_ferme_oriente': True, 'paires_qui_se_coupent': 0},
              'ecarts_de_fidelite': {'relief': 1.04, 'recouvrement': 0.0012}, 'affichage_inchange': True}
REFUS['imprimable'] = IMPRIMABLE
RAFFINAGE_ATTENDU = {'ok': True, 'adopte': False, 'moteur': 'direct3d_v3', 'motif': "le juge préfère l'original"}

# Script factice : écrit ses arguments à côté de lui et rend le refus ci-dessus, code de sortie 1 comme le vrai.
FAUX_PIPELINE = (
    'import json, sys\n'
    'from pathlib import Path\n'
    'Path(__file__).with_name("argv.json").write_text(json.dumps(sys.argv[1:]))\n'
    'print("PROGRESS:juge:livraison REFUSÉE")\n'
    'print(json.dumps(json.loads(%r)))\n'
    'sys.exit(1)\n'
) % json.dumps(REFUS)


class VerdictDeLivraison(unittest.TestCase):
    def test_judge_is_passed_unchanged_and_last_shape_stage_is_summarized(self):
        v = pipeline_delivery.verdict_de_livraison(REFUS)
        self.assertIs(v['juge'], JUGE)
        self.assertEqual(v['raffinage_forme'], RAFFINAGE_ATTENDU)
        vide = {'juge': None, 'raffinage_forme': None, 'imprimable': None}
        self.assertEqual(pipeline_delivery.verdict_de_livraison({'ok': True}), vide)
        self.assertEqual(pipeline_delivery.verdict_de_livraison(None), vide)
        self.assertIs(pipeline_delivery.verdict_de_livraison({'imprimable': IMPRIMABLE})['imprimable'], IMPRIMABLE)

    def test_command_line_sentences_say_where_the_printable_solid_is_or_why_absent(self):
        texte = '\n'.join(pipeline_delivery.lignes_du_verdict({**REFUS, 'imprimable': IMPRIMABLE}))
        self.assertIn('solide imprimable : /run/modele/modele_couleurs.imprimable.stl', texte)
        self.assertIn('fidélité relief : +1.04', texte)
        absent = {'present': False, 'motif': 'le solide invente l\'objet'}
        self.assertIn("solide imprimable : absent — le solide invente l'objet",
                      pipeline_delivery.lignes_du_verdict({'imprimable': absent}))

    def test_command_line_sentences_say_verdict_motive_misses_and_shape(self):
        texte = '\n'.join(pipeline_delivery.lignes_du_verdict(REFUS))
        self.assertIn('verdict du juge mesuré : refusé', texte)
        self.assertIn('motif : ' + JUGE['resume'], texte)
        self.assertIn('manque : [statique] solidite — ouverture (mesuré 0.031, seuil au plus 0.01)', texte)
        self.assertIn('non jugées : scene_coherente', texte)
        self.assertIn('régénérable : oui', texte)
        self.assertIn("raffinage de forme : non adopté — le juge préfère l'original", texte)
        self.assertEqual(pipeline_delivery.lignes_du_verdict({'ok': True}), ['verdict du juge mesuré : absent du résultat'])


class OptionsDuPont(unittest.TestCase):
    def test_options_map_to_pipeline_flags(self):
        args, erreur = BRIDGE.options_3d_en_arguments({
            'engine': 'Trellis', 'animation': 'on', 'allow_scene': False, 'defer_motion': True,
            'raffinage_forme': False, 'raffinage_moteurs': ['direct3d_v3', 'ultrashape']})
        self.assertIsNone(erreur)
        self.assertEqual(args, ['--engine', 'trellis', '--animation', 'on', '--no-scene', '--defer-motion',
                                '--raffinage-forme', 'off', '--raffinage-moteurs', 'direct3d_v3,ultrashape'])
        self.assertEqual(BRIDGE.options_3d_en_arguments({}), ([], None))
        self.assertEqual(BRIDGE.options_3d_en_arguments({'raffinage_forme': 'on'})[0], ['--raffinage-forme', 'on'])
        self.assertEqual(BRIDGE.options_3d_en_arguments({'imprimable': True})[0], ['--imprimable', 'on'])
        self.assertEqual(BRIDGE.options_3d_en_arguments({'imprimable': 'off'})[0], ['--imprimable', 'off'])

    def test_unknown_values_are_refused_with_their_motive(self):
        for corps in ({'engine': 'meshy'}, {'animation': 'peut-etre'}, {'raffinage_forme': 'parfois'},
                      {'imprimable': 'peut-etre'},
                      {'raffinage_moteurs': 'direct3d; rm -rf /'}):
            with self.subTest(corps=corps):
                args, erreur = BRIDGE.options_3d_en_arguments(corps)
                self.assertEqual(args, [])
                self.assertTrue(erreur)


class RoutesDuPont(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name) / 'application'
        self.services = self.workspace / 'python-services'
        self.services.mkdir(parents=True)
        (self.services / 'aurora_3d_pipeline.py').write_text(FAUX_PIPELINE, encoding='utf-8')
        for module, attribut, valeur in ((VITE, 'WORKSPACE', str(self.workspace)),
                                         (BRIDGE, 'WORKSPACE', str(self.workspace)),
                                         (BRIDGE, '_EXT_3D_DIR', str(self.workspace / 'output/3d')),
                                         (BRIDGE, '_EXT_3D_JOBS', {})):
            p = patch.object(module, attribut, valeur)
            p.start()
            self.addCleanup(p.stop)
        real_run = subprocess.run

        def fixture_command(argv, *args, **kwargs):
            self.assertEqual(Path(argv[1]).resolve().parent, self.services.resolve(), 'Only fixture scripts may run')
            return real_run(argv, *args, **kwargs)
        for module in (VITE, BRIDGE):
            p = patch.object(module.subprocess, 'run', side_effect=fixture_command)
            p.start()
            self.addCleanup(p.stop)
        self.app = Flask(__name__)
        self.app.register_blueprint(VITE.vite_bp)
        self.client = self.app.test_client()

    def argv(self):
        return json.loads((self.services / 'argv.json').read_text(encoding="utf-8"))

    def test_run_pipeline_refusal_passes_judge_and_shape_stage_through(self):
        r = self.client.post('/api/3d/run-pipeline', json={
            'prompt': 'fixture', 'run_id': 'run_current', 'engine': 'trellis', 'animation': 'off',
            'raffinage_forme': 'off', 'allow_scene': False, 'imprimable': True})
        self.assertEqual(r.status_code, 500)
        self.assertEqual(r.json['imprimable'], IMPRIMABLE)
        self.assertFalse(r.json['ok'])
        self.assertEqual(r.json['juge'], JUGE)
        self.assertEqual(r.json['raffinage_forme'], RAFFINAGE_ATTENDU)
        self.assertEqual(r.json['error'], REFUS['error'])
        self.assertEqual(r.json['pipeline_partiel']['juge'], JUGE)
        argv = self.argv()
        for attendu in (['--engine', 'trellis'], ['--animation', 'off'], ['--raffinage-forme', 'off'],
                        ['--imprimable', 'on']):
            i = argv.index(attendu[0])
            self.assertEqual(argv[i:i + 2], attendu)
        self.assertIn('--no-scene', argv)

    def test_run_pipeline_success_also_carries_the_verdict(self):
        accepte = {**REFUS, 'ok': True, 'error': None, 'juge': {**JUGE, 'verdict': 'accepte', 'manques': []}}
        (self.services / 'aurora_3d_pipeline.py').write_text(
            'import json\nprint(json.dumps(json.loads(%r)))\n' % json.dumps(accepte), encoding='utf-8')
        r = self.client.post('/api/3d/run-pipeline', json={'prompt': 'fixture', 'run_id': 'run_ok'})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json['juge'], accepte['juge'])
        self.assertEqual(r.json['raffinage_forme'], RAFFINAGE_ATTENDU)

    def test_run_pipeline_refuses_an_unknown_engine_without_spawning(self):
        with patch.object(VITE.subprocess, 'run') as commande:
            r = self.client.post('/api/3d/run-pipeline', json={'prompt': 'fixture', 'run_id': 'x', 'engine': 'meshy'})
        commande.assert_not_called()
        self.assertEqual(r.status_code, 400)
        self.assertIn('engine', r.json['error'])

    def test_cowork_3d_reads_the_refusal_from_stdout_not_only_stderr(self):
        with self.app.app_context():
            reponse, statut = VITE._aurora_3d('generate', {'prompt': 'fixture', 'run_id': 'cw', 'raffinage_forme': 'on',
                                                         'imprimable': 'on'})
        self.assertEqual(statut, 500)
        self.assertEqual(reponse.json['juge'], JUGE)
        self.assertEqual(reponse.json['raffinage_forme'], RAFFINAGE_ATTENDU)
        self.assertEqual(reponse.json['error'], REFUS['error'])
        self.assertIn('--raffinage-forme', self.argv())
        self.assertEqual(self.argv()[self.argv().index('--imprimable') + 1], 'on')
        self.assertEqual(reponse.json['imprimable'], IMPRIMABLE)

    def test_external_job_status_carries_the_verdict(self):
        BRIDGE._EXT_3D_JOBS['fixture'] = {'run_id': 'run_current', 'prompt': 'fixture', 'force': False,
                                          'subject_kind': None,
                                          'options_args': BRIDGE.options_3d_en_arguments(
                                              {'engine': 'trellis', 'imprimable': True})[0],
                                          'state': 'queued', 'started': 0, 'finished': None, 'step': '',
                                          'attempts': 0}
        (self.workspace / 'output/3d').mkdir(parents=True)
        BRIDGE._ext_3d_worker('fixture')
        job = BRIDGE._EXT_3D_JOBS['fixture']
        self.assertEqual(job['state'], 'failed')
        self.assertEqual(job['juge'], JUGE)
        self.assertEqual(job['raffinage_forme'], RAFFINAGE_ATTENDU)
        self.assertIn('juge_mesure', job['error'])
        self.assertEqual(self.argv()[self.argv().index('--engine') + 1], 'trellis')
        self.assertEqual(self.argv()[self.argv().index('--imprimable') + 1], 'on')
        self.assertEqual(job['imprimable'], IMPRIMABLE)


class SuiteImprimable(unittest.TestCase):
    def test_external_status_and_cli_read_the_follow_up_state_from_its_journal(self):
        with tempfile.TemporaryDirectory() as dossier:
            journal = Path(dossier) / 'imprimable.json'
            en_cours = {'etat': 'en_cours', 'present': False, 'journal': str(journal),
                        'stl_attendu': '/run/modele/m.imprimable.stl', 'glb_attendu': '/run/modele/m.imprimable.glb'}
            vivante = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)', '--suite-imprimable'])
            self.addCleanup(vivante.wait)
            self.addCleanup(vivante.terminate)
            journal.write_text(json.dumps({**en_cours, 'pid': vivante.pid, 'resume': en_cours}))
            self.assertEqual(BRIDGE.imprimable_3d(en_cours)['etat'], 'en_cours')
            texte = '\n'.join(pipeline_delivery.lignes_du_verdict({'imprimable': en_cours}))
            self.assertIn('solide imprimable : en cours — /run/modele/m.imprimable.stl', texte)
            fini = {**IMPRIMABLE, 'etat': 'present'}
            journal.write_text(json.dumps({'etat': 'present', 'resume': fini}))
            self.assertEqual(BRIDGE.imprimable_3d(en_cours), fini)
            BRIDGE._EXT_3D_JOBS['suite'] = {'state': 'done', 'started': 0, 'finished': 1, 'step': '', 'attempts': 1,
                                            'imprimable': en_cours, 'glb_url': None, 'audit': None}
            try:
                app = Flask(__name__)
                with app.test_request_context('/api/ext/3d/status/suite'), \
                        patch.object(BRIDGE, '_ext_auth', return_value=(True, {}, None)), \
                        patch.object(BRIDGE, '_ext_origin_for', return_value=True), \
                        patch.object(BRIDGE, '_ext_cors', side_effect=lambda r, rec=None: r):
                    r = BRIDGE.ext_3d_status('suite')
                    corps = (r[0] if isinstance(r, tuple) else r).json
                self.assertEqual(corps['imprimable'], fini)
            finally:
                BRIDGE._EXT_3D_JOBS.pop('suite', None)


class LigneDeCommande(unittest.TestCase):
    def args(self):
        return SimpleNamespace(prompt='un vase', purpose='visual_preview', engine='trellis', animation='off',
                             subject_kind=None, motion_prompt=None, images=['a.png', 'b.png'], contrat=None,
                             vues='unique', max_precision=True, no_scene=True, defer_motion=False, force=False,
                             raffinage_forme='off', raffinage_moteurs='direct3d_v3,ultrashape', imprimable='on')

    def test_aurora_3d_forwards_every_option_under_the_pipeline_names(self):
        cmd = CLI.arguments_3d(self.args(), 'un_vase', Path('/sortie'))
        self.assertTrue(cmd[1].endswith('aurora_3d_pipeline.py'))
        texte = ' '.join(cmd)
        for attendu in ('--engine trellis', '--animation off', '--image a.png --image b.png', '--single-view',
                        '--max-precision', '--no-scene', '--raffinage-forme off',
                        '--raffinage-moteurs direct3d_v3,ultrashape', '--purpose visual_preview',
                        '--imprimable on'):
            self.assertIn(attendu, texte)
        self.assertNotIn('--defer-motion', cmd)

    def test_aurora_3d_prints_pipeline_output_unchanged_then_the_verdict(self):
        sortie_pipeline = 'PROGRESS:juge:livraison REFUSÉE\n' + json.dumps(REFUS) + '\n'

        class FauxProcessus:
            def __init__(self, *a, **k):
                self.stdout = io.StringIO(sortie_pipeline)

            def wait(self):
                return 1
        tampon = io.StringIO()
        with tempfile.TemporaryDirectory() as dossier, \
                patch.object(CLI, 'get_module_output_dir', return_value=Path(dossier)), \
                patch.object(CLI.subprocess, 'Popen', FauxProcessus), patch.object(sys, 'stdout', tampon):
            code = CLI.cmd_3d(SimpleNamespace(**{**vars(self.args()), 'projet': 'vase'}))
        self.assertEqual(code, 1)
        texte = tampon.getvalue()
        self.assertIn(json.dumps(REFUS), texte)
        self.assertIn('verdict du juge mesuré : refusé', texte)
        self.assertIn("raffinage de forme : non adopté — le juge préfère l'original", texte)
        self.assertIn('solide imprimable : /run/modele/modele_couleurs.imprimable.stl', texte)
        self.assertEqual(CLI.resultat_final(sortie_pipeline), REFUS)


class OutilMcpNatif(unittest.TestCase):
    def test_generate_3d_model_returns_the_verdict_and_always_names_a_run(self):
        import aurora_native_mcp
        vu = {}

        def faux_run(cmd, **kwargs):
            vu['cmd'] = cmd
            return SimpleNamespace(returncode=1, stdout='PROGRESS:x\n' + json.dumps(REFUS) + '\n', stderr='')
        with patch.object(aurora_native_mcp.subprocess, 'run', faux_run):
            r = aurora_native_mcp.generate_3d_model('un vase')
        self.assertIn('--run-id', vu['cmd'])
        self.assertTrue(vu['cmd'][vu['cmd'].index('--run-id') + 1])
        self.assertFalse(r['ok'])
        self.assertEqual(r['juge'], JUGE)
        self.assertEqual(r['raffinage_forme'], RAFFINAGE_ATTENDU)
        self.assertEqual(r['imprimable'], IMPRIMABLE)
        self.assertEqual(r['error'], REFUS['error'])


class PipelineEnLigneDeCommande(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import aurora_3d_pipeline
        cls.P = aurora_3d_pipeline

    def test_pretty_output_states_the_refusal_motive(self):
        texte = self.P.render_pretty(REFUS)
        self.assertTrue(texte.startswith('FAIL: juge_mesure:'))
        self.assertIn('manque : [statique] solidite', texte)
        self.assertIn('raffinage de forme : non adopté', texte)

    def test_shape_refinement_flags_set_the_switches_of_raffinage_geometrie(self):
        import raffinage_geometrie
        sortie = io.StringIO()
        argv = ['aurora_3d_pipeline.py', '--check-runtime', '--raffinage-forme', 'off',
                '--raffinage-moteurs', 'direct3d_v3,ultrashape']
        with patch.dict(os.environ, {}, clear=False), patch.object(sys, 'argv', argv), \
                patch.object(self.P, 'check_neural_runtime', return_value={'ok': True}), \
                patch.object(sys, 'stdout', sortie):
            self.assertEqual(self.P.main(), 0)
            self.assertFalse(raffinage_geometrie.active())
            self.assertEqual(raffinage_geometrie.moteurs_demandes(), ('direct3d_v3', 'ultrashape'))
        with patch.dict(os.environ, {'AURORA_RAFFINAGE_FORME': '0'}), \
                patch.object(sys, 'argv', ['aurora_3d_pipeline.py', '--check-runtime', '--raffinage-forme', 'on']), \
                patch.object(self.P, 'check_neural_runtime', return_value={'ok': True}), \
                patch.object(sys, 'stdout', io.StringIO()):
            self.P.main()
            self.assertTrue(raffinage_geometrie.active())

    def test_printable_flag_sets_the_switch_read_after_delivery(self):
        for valeur, attendu in (('on', '1'), ('off', '0')):
            with patch.dict(os.environ, {}, clear=False), \
                    patch.object(sys, 'argv', ['aurora_3d_pipeline.py', '--check-runtime', '--imprimable', valeur]), \
                    patch.object(self.P, 'check_neural_runtime', return_value={'ok': True}), \
                    patch.object(sys, 'stdout', io.StringIO()):
                self.assertEqual(self.P.main(), 0)
                self.assertEqual(os.environ.get('AURORA_IMPRIMABLE'), attendu)

    def test_run_pipeline_exports_only_when_asked(self):
        vu = []
        fini = {'ok': True, 'final_mesh': None, 'audit_trail': []}
        with patch.object(self.P, '_run_pipeline_core', return_value=dict(fini)), \
                patch.object(self.P, '_exporter_l_imprimable', side_effect=lambda r, i: vu.append(r) or IMPRIMABLE), \
                patch.object(self.P, '_ajouter_au_journal_d_audit'):
            with patch.dict(os.environ, {'AURORA_IMPRIMABLE': '0'}):
                self.assertNotIn('imprimable', self.P.run_pipeline('un vase', 'r0'))
            with patch.dict(os.environ, {'AURORA_IMPRIMABLE': '1'}):
                self.assertEqual(self.P.run_pipeline('un vase', 'r1')['imprimable'], IMPRIMABLE)
        self.assertEqual(len(vu), 1)


if __name__ == '__main__':
    unittest.main()
