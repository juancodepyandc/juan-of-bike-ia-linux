// Verdict d'une livraison 3D, lu tel que le pipeline l'écrit (`juge`, étape `raffinage_forme` de `audit_trail`).
// Même contrat que le pont (`verdict_3d`) et la ligne de commande (`pipeline_delivery.lignes_du_verdict`) : rien
// n'est recalculé ici, les phrases ne font que lire ces champs pour les montrer à l'utilisateur.

export type MeasuredJudgeMiss = {
  fichier?: string
  exigence?: string
  cle?: string
  libelle?: string
  statut?: string
  mesure?: number | null
  seuil?: number | null
  sens?: 'min' | 'max' | string
  motif?: string | null
}

export type MeasuredJudge = {
  verdict?: 'accepte' | 'refuse' | 'incomplet' | string
  resume?: string
  manques?: MeasuredJudgeMiss[]
  non_jugees?: string[]
  regenerable?: boolean
}

export type ShapeRefinement = { ok?: boolean; adopte?: boolean; moteur?: string | null; motif?: string | null }

// Résumé de l'export imprimable (`export_imprimable.resume`), présent seulement quand il a été demandé.
export type PrintableExport = {
  etat?: 'en_cours' | 'present' | 'absent' | string
  present?: boolean
  stl_attendu?: string | null
  glb_attendu?: string | null
  journal?: string | null
  motif?: string | null
  stl?: string | null
  glb?: string | null
  ecarts_de_fidelite?: Record<string, number> | null
}

export type PipelineVerdictSource = {
  juge?: MeasuredJudge | null
  imprimable?: PrintableExport | null
  audit_trail?: ({ stage?: string } & ShapeRefinement)[] | null
} | null | undefined

export type ThreeDVerdictSummary = {
  verdict: string | null
  motive: string | null
  shapeRefinement: string | null
  printable: string | null
}

const VERDICT_LABELS: Record<string, string> = { accepte: 'accepté', refuse: 'refusé', incomplet: 'incomplet' }

export function shapeRefinementOf(result: PipelineVerdictSource): ShapeRefinement | null {
  const audit = Array.isArray(result?.audit_trail) ? result.audit_trail : []
  for (let i = audit.length - 1; i >= 0; i -= 1) {
    const stage = audit[i]
    if (stage && stage.stage === 'raffinage_forme') {
      return { ok: stage.ok, adopte: stage.adopte, moteur: stage.moteur ?? null, motif: stage.motif ?? null }
    }
  }
  return null
}

function describeMiss(miss: MeasuredJudgeMiss): string {
  const where = miss.fichier ? `[${miss.fichier}] ` : ''
  const what = miss.libelle || miss.cle || 'contrôle'
  const measured = miss.mesure === null || miss.mesure === undefined ? '?' : String(miss.mesure)
  const bound = miss.seuil === null || miss.seuil === undefined
    ? ''
    : `, seuil ${miss.sens === 'max' ? 'au plus' : 'au moins'} ${miss.seuil}`
  return `${where}${miss.exigence || '?'} — ${what} (mesuré ${measured}${bound})`
}

export function summarizeThreeDVerdict(result: PipelineVerdictSource, maxManques = 4): ThreeDVerdictSummary {
  const judge = result?.juge
  let verdict: string | null = null
  let motive: string | null = null
  if (judge && typeof judge === 'object' && judge.verdict) {
    verdict = `Verdict mesuré : ${VERDICT_LABELS[judge.verdict] || judge.verdict}`
    if (judge.verdict !== 'accepte') {
      const parts: string[] = []
      if (judge.resume) parts.push(String(judge.resume))
      const misses = (judge.manques || []).filter((m) => m && typeof m === 'object')
      if (misses.length) {
        const shown = misses.slice(0, maxManques).map(describeMiss)
        parts.push(`Manques : ${shown.join(' ; ')}${misses.length > shown.length ? ` ; et ${misses.length - shown.length} autre(s)` : ''}`)
      }
      if (judge.non_jugees?.length) parts.push(`Non jugées : ${judge.non_jugees.join(', ')}`)
      if (judge.regenerable !== undefined) parts.push(judge.regenerable ? 'Un nouveau tirage peut corriger.' : 'Un nouveau tirage ne corrigerait pas.')
      motive = parts.length ? parts.join('. ') : null
    } else if (judge.resume) {
      motive = String(judge.resume)
    }
  }
  const refinement = shapeRefinementOf(result)
  let shapeRefinement: string | null = null
  if (refinement) {
    shapeRefinement = refinement.adopte
      ? `Forme raffinée adoptée (${refinement.moteur || 'moteur non dit'}).`
      : `Forme raffinée non adoptée : ${refinement.motif || 'motif non dit'}.`
  }
  const printableExport = result?.imprimable
  let printable: string | null = null
  if (printableExport && typeof printableExport === 'object') {
    if (printableExport.etat === 'en_cours') {
      const files = [printableExport.stl_attendu, printableExport.glb_attendu].filter(Boolean).join(' et ')
      printable = `Imprimable en cours : ${files || 'chemins non dits'} à la fin de l’export.`
    } else {
      printable = printableExport.present
        ? `Solide imprimable écrit à côté du modèle : ${printableExport.stl || printableExport.glb || 'chemin non dit'}.`
        : `Solide imprimable absent : ${printableExport.motif || 'motif non dit'}.`
    }
  }
  return { verdict, motive, shapeRefinement, printable }
}

/** Une phrase pour le message de l'assistant : verdict, motif (refus compris), sort de la forme raffinée. */
export function describeThreeDVerdict(result: PipelineVerdictSource): string {
  const { verdict, motive, shapeRefinement, printable } = summarizeThreeDVerdict(result)
  const shortMotive = motive ? motive.slice(0, 900).replace(/[.\s]+$/, '') : ''
  return [verdict ? `${verdict}${shortMotive ? ` — ${shortMotive}` : ''}.` : '', shapeRefinement || '', printable || '']
    .filter(Boolean).join(' ')
}

// Options du pipeline que le pont (`options_3d_en_arguments`) et la ligne de commande (`scripts/aurora 3d`) exposent
// sous les mêmes noms. Une valeur absente ou inconnue n'ajoute rien : le pipeline garde sa décision par défaut.
export type PipelineOptionPrefs = {
  engine?: string | null
  raffinageForme?: string | null
  raffinageMoteurs?: string | null
  imprimable?: string | null
}

export function pipelineOptionArgs(prefs: PipelineOptionPrefs): string[] {
  const args: string[] = []
  const engine = (prefs.engine || '').trim().toLowerCase()
  if (['auto', 'hunyuan3d', 'trellis'].includes(engine)) args.push('--engine', engine)
  const forme = (prefs.raffinageForme || '').trim().toLowerCase()
  if (forme === 'on' || forme === 'off') args.push('--raffinage-forme', forme)
  const moteurs = (prefs.raffinageMoteurs || '').split(',').map((m) => m.trim()).filter(Boolean)
  if (moteurs.length && moteurs.every((m) => /^[a-z0-9_]+$/.test(m))) args.push('--raffinage-moteurs', moteurs.join(','))
  const imprimable = (prefs.imprimable || '').trim().toLowerCase()
  if (imprimable === 'on' || imprimable === 'off') args.push('--imprimable', imprimable)
  return args
}
