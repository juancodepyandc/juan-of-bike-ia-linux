#!/usr/bin/env node
// Verdict d'une livraison 3D : l'interface dit le verdict du juge mesuré, le motif d'un refus (résumé et manques)
// et le sort de la forme raffinée, lus dans le résultat du pipeline sans rien recalculer. Mêmes champs que le pont
// (`verdict_3d`) et la ligne de commande (`pipeline_delivery.lignes_du_verdict`).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { describeThreeDVerdict, pipelineOptionArgs, shapeRefinementOf, summarizeThreeDVerdict } from '../src/services/threeDVerdict.ts'

const REFUS = {
  ok: false,
  error: 'juge_mesure: statique : solidite — ouverture mesurée 0.031',
  juge: {
    verdict: 'refuse', regenerable: true, non_jugees: ['scene_coherente'],
    resume: 'statique : solidite : ouverture — mesuré 0.031, attendu au plus 0.01',
    manques: [{ fichier: 'statique', exigence: 'solidite', cle: 'ouverture', libelle: 'ouverture', statut: 'manque', mesure: 0.031, seuil: 0.01, sens: 'max' }],
  },
  audit_trail: [
    { stage: 'raffinage_forme', ok: true, adopte: true, moteur: 'ancien' },
    { stage: 'echelle_reelle', ok: true },
    { stage: 'raffinage_forme', ok: true, adopte: false, moteur: 'direct3d_v3', motif: 'le juge préfère l’original' },
  ],
}

test('a refusal shows the verdict, the motive with each miss, and why the refined shape was not adopted', () => {
  const s = summarizeThreeDVerdict(REFUS)
  assert.equal(s.verdict, 'Verdict mesuré : refusé')
  assert.match(s.motive, /ouverture — mesuré 0\.031, attendu au plus 0\.01/)
  assert.match(s.motive, /\[statique\] solidite — ouverture \(mesuré 0\.031, seuil au plus 0\.01\)/)
  assert.match(s.motive, /Non jugées : scene_coherente/)
  assert.match(s.motive, /nouveau tirage peut corriger/)
  assert.equal(s.shapeRefinement, 'Forme raffinée non adoptée : le juge préfère l’original.')
  const line = describeThreeDVerdict(REFUS)
  assert.match(line, /^Verdict mesuré : refusé — /)
  assert.match(line, /Forme raffinée non adoptée/)
})

test('the last raffinage_forme stage of the audit is the one reported', () => {
  assert.deepEqual(shapeRefinementOf(REFUS), { ok: true, adopte: false, moteur: 'direct3d_v3', motif: 'le juge préfère l’original' })
  assert.equal(shapeRefinementOf({ audit_trail: [{ stage: 'autre' }] }), null)
  assert.equal(shapeRefinementOf(null), null)
})

test('an accepted delivery with an adopted refinement says so; a result without judge says nothing invented', () => {
  const accepted = { juge: { verdict: 'accepte', resume: 'accepté : 5 exigence(s) tenue(s)' }, audit_trail: [{ stage: 'raffinage_forme', adopte: true, moteur: 'direct3d_v3' }] }
  assert.equal(describeThreeDVerdict(accepted), 'Verdict mesuré : accepté — accepté : 5 exigence(s) tenue(s). Forme raffinée adoptée (direct3d_v3).')
  assert.equal(describeThreeDVerdict({ ok: true }), '')
})

test('pipeline options use the same flags as the bridge and the command line, unknown values add nothing', () => {
  assert.deepEqual(pipelineOptionArgs({ engine: 'trellis', raffinageForme: 'off', raffinageMoteurs: 'direct3d_v3, ultrashape' }),
    ['--engine', 'trellis', '--raffinage-forme', 'off', '--raffinage-moteurs', 'direct3d_v3,ultrashape'])
  assert.deepEqual(pipelineOptionArgs({ engine: 'meshy', raffinageForme: 'peut-être', raffinageMoteurs: 'rm -rf' }), [])
  assert.deepEqual(pipelineOptionArgs({}), [])
  assert.deepEqual(pipelineOptionArgs({ imprimable: 'on' }), ['--imprimable', 'on'])
  assert.deepEqual(pipelineOptionArgs({ imprimable: 'parfois' }), [])
})

test('the printable export says where the solid is, or why it is absent, never more', () => {
  const present = { imprimable: { present: true, stl: '/run/modele/modele_couleurs.imprimable.stl' } }
  assert.equal(summarizeThreeDVerdict(present).printable, 'Solide imprimable écrit à côté du modèle : /run/modele/modele_couleurs.imprimable.stl.')
  assert.match(describeThreeDVerdict(present), /Solide imprimable écrit/)
  assert.equal(summarizeThreeDVerdict({ imprimable: { present: false, motif: 'livraison refusée : rien à exporter' } }).printable,
    'Solide imprimable absent : livraison refusée : rien à exporter.')
  assert.equal(summarizeThreeDVerdict({ ok: true }).printable, null)
  const running = { imprimable: { etat: 'en_cours', present: false, stl_attendu: '/run/modele/m.imprimable.stl', glb_attendu: '/run/modele/m.imprimable.glb' } }
  assert.equal(summarizeThreeDVerdict(running).printable,
    'Imprimable en cours : /run/modele/m.imprimable.stl et /run/modele/m.imprimable.glb à la fin de l’export.')
})
