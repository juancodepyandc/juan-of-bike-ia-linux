import type { ThreeDRelation } from './threeDRelation.ts'
export type RigSubject = 'humanoid' | 'quadruped' | 'existing' | 'none'
export type SourceContext = { subjectKind?: string; rigSubject?: RigSubject; description?: string }
export function planThreeDEdit(hasMesh: boolean, relation: ThreeDRelation | null, motionEnabled: boolean, hasAttachments: boolean) {
  const continuation = hasMesh && relation?.continuation === true
  const articulate = continuation && relation.mesh_edit !== 'none' && !relation.reference_edit && !hasAttachments
  const deltaModify = continuation && !articulate && Boolean(relation?.delta_edit) && !hasAttachments
  const mode = (motionEnabled || relation?.mesh_edit === 'motion') ? 'animation' as const : 'static_pose' as const
  return { continuation, articulate, deltaModify, reconstructFromSource: continuation && !articulate, mode }
}
export function sourceRig(context: SourceContext | null, relation: ThreeDRelation | null): RigSubject | 'auto' {
  return context?.rigSubject || relation?.source_rig || (context?.subjectKind === 'character' ? 'humanoid' : 'auto')
}
/** Read source identity from its delivery, never classify anatomy from a new pose. */
export async function readThreeDSourceContext(mesh: string, read: (path: string) => Promise<string>): Promise<SourceContext | null> {
  const root = mesh.replaceAll(String.fromCharCode(92), '/').match(/^(.*\/juan_bike_\d+)\//)?.[1]
  if (!root) return null
  let combined: Record<string, unknown> = {}
  for (const file of ['journal/rapport.json', 'journal/rapport_final.json', 'journal/manifest.json', 'audits/manifest.json', 'journal/final_manifest.json', 'audits/final_manifest.json']) {
    try {
      const parsed = JSON.parse(await read(`${root}/${file}`)) as Record<string, unknown>
      if (parsed && typeof parsed === 'object') {
        const nestedManifest = parsed.manifest
        if (nestedManifest && typeof nestedManifest === 'object' && !Array.isArray(nestedManifest)) {
          combined = { ...combined, ...(nestedManifest as Record<string, unknown>) }
        }
        combined = { ...combined, ...parsed }
      }
    } catch { /* Older layout or unavailable file. */ }
  }
  const rig = combined.rig_subject
  return {
    subjectKind: typeof combined.source_subject_kind === 'string' ? combined.source_subject_kind : typeof combined.subject_kind === 'string' ? combined.subject_kind : undefined,
    rigSubject: ['humanoid','quadruped','existing','none'].includes(String(rig)) ? rig as RigSubject : undefined,
    description: typeof combined.subject_description === 'string' ? combined.subject_description : typeof combined.effective_request === 'string' ? combined.effective_request : typeof combined.prompt === 'string' ? combined.prompt : undefined,
  }
}
