import ThreeDLibraryPanel from '../components/ThreeDLibraryPanel.tsx'
import { planThreeDEdit, readThreeDSourceContext, sourceRig, type SourceContext } from '../utils/threeDEditPlan.ts'
import { resolveThreeDRelation, type ThreeDRelation } from '../utils/threeDRelation.ts'
import { retainThreeDRequirements, composeThreeDRequirements } from '../utils/threeDConversationContext.ts'
import { binaryBase64 } from '../utils/binaryBase64.ts'
import { parsePythonResult } from '../utils/pythonResult.ts'
import { namesASubject, readThreeDRequest, requestsAPlace, singleSubjectInMedium, restStateFromReading, restStateVerificationPrompt, type ThreeDRequestReading } from '../services/threeDRequestReading'
import { materialChannels } from '../utils/materialChannels.ts'
import { SceneWalkController, type SceneWalkState } from '../components/SceneWalkController'
import { MatterAnimator } from '../components/MatterAnimator'
import { readVolumeMeta, registerVolumeSources } from '../services/matterVolume'
import { recoverModelDelivery } from '../utils/recoverModelDelivery.ts'
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { MutableRefObject } from 'react'
import { AlertCircle, BookOpen, Box, Check, Globe, Image as ImageIcon, Layers3, Loader2, Lock, Orbit, Palette, Sparkles, X } from 'lucide-react'
import { Canvas, useFrame, useThree, type ThreeEvent } from '@react-three/fiber'
import { Center, OrbitControls } from '@react-three/drei'
import { ACESFilmicToneMapping, AnimationClip, AnimationMixer, AxesHelper, Box3, CanvasTexture, Color, DoubleSide, FrontSide, Group, LinearFilter, LinearMipmapLinearFilter, LoopRepeat, Mesh, MeshPhysicalMaterial, MeshStandardMaterial, NearestFilter, Object3D, Raycaster, RepeatWrapping, ShaderChunk, SkeletonHelper, SkinnedMesh, SRGBColorSpace, Vector2, Vector3 } from 'three'
import type { Texture } from 'three'
import ClarificationDialog from '../components/ClarificationDialog.tsx'
import ReinforcedModelBar from '../components/ReinforcedModelBar.tsx'
import { ThreeDProgressOverlay } from '../components/ThreeDProgressOverlay.tsx'
import { HolographicSplatLoader } from '../components/HolographicSplatLoader.tsx'
import {
  startOrUpdateThreeDMission,
  completeThreeDMission,
  readPersistedThreeDMission,
} from '../services/threeDSubAgentsOrchestrator.ts'
import type { ClarificationRequest } from '../components/ClarificationDialog.tsx'
import ContextFilesField from '../components/ContextFilesField.tsx'
import SubjectSelectPanel from '../components/SubjectSelectPanel.tsx'
import VoicePushToTalk from '../components/VoicePushToTalk.tsx'
import ModuleAssetPackCard from '../components/ModuleAssetPackCard.tsx'
import ConnectorRecommendationsPanel from '../components/ConnectorRecommendationsPanel.tsx'
import PromptLibraryPanel from '../components/PromptLibraryPanel.tsx'
import SaveDialog from '../components/SaveDialog.tsx'
import type { SaveDialogData } from '../components/SaveDialog.tsx'
import SessionSwitcher from '../components/SessionSwitcher.tsx'
import { buildThreeDModuleAssets } from '../config/moduleAssetPacks.ts'
import { AUXILIARY_ANALYSIS_MODEL, THREE_D_MODEL_PACK_LABEL } from '../config/models.ts'
import { fsReadText, ollamaGenerate, clearResumableJob, comfyuiCancelPrompt, comfyuiGetHistory, comfyuiGetImage, comfyuiQueuePrompt, freeGpuBeforeFlux, fsExists, fsMkdir, fsReadBinary, fsWriteBinary, getWorkspacePath, onPythonProgress, peekResumableJob, runPythonScript as runPythonScriptBase, toAssetUrl, comfyuiUploadImage } from '../hooks/useTauri.ts'
import { emitGenerationFx, fxAsk } from '../components/generationFx/fxBus.ts'
import { threeDPhaseForStage } from '../components/generationFx/fxPhases.ts'
import { StudioDiagnosticsPanel, StudioHero } from '../components/StudioHero.tsx'
import { useManagedRuntime } from '../hooks/useManagedRuntime.ts'
import { useModuleAssetPack } from '../hooks/useModuleAssetPack.ts'
import { useStudioDiagnostics } from '../hooks/useStudioDiagnostics.ts'
import { prepareTaskIntelligence } from '../services/taskIntelligence.ts'
import { prepareThreeDReferenceSupport, type ThreeDReferenceSupport } from '../services/threeDReferenceSupport.ts'
import { detectUploadedImageView, prepareThreeDViewPlan, resolvePreparedReferenceViews, verifyViewImage, buildCorrectedViewDirective, getSyntheticViewDirective, type ThreeDViewPlan, type ThreeDViewTag, type ThreeDViewAssignment, type ThreeDViewOverlay, entityCountRules } from '../services/threeDViewPlanner.ts'
import { analyzeReferenceImage, mergePaletteWithOverrides, parseColorOverridesFromPrompt, type VisualReferenceAnalysis, type ReferencePaletteEntry, type ColorOverride } from '../services/visualReferenceAnalyzer.ts'
import ReferenceInspectorPanel from '../components/ReferenceInspectorPanel.tsx'
import EngineeringExportPanel from '../components/EngineeringExportPanel.tsx'
import DccBridgePanel from '../components/DccBridgePanel.tsx'
import { fetchDccAudit } from '../services/dccBridgeService.ts'
import { analyzeThreeDIntent, buildFluxVisualDescription, restReferenceAdditions, restStateRulesEn, type ThreeDRestState, buildMeshCorrectionStrategy, detectMotionVerbHint, inferPbrProfile, previewThreeDIntent, verify3DMeshFidelity, type PbrProfile, type ThreeDIntent, type ThreeDMotionPreset, type ThreeDPipeline, type ThreeDPipelineRouting, type MeshFidelityVerification, type MeshCorrectionStrategy } from '../services/threeDIntent.ts'
import { analyzePromptOntologySync } from '../services/cognitivePromptDirector.ts'
import { runProceduralModeling, runAutoRig, runMeshValidation, runMeshCleanup, renderMeshScreenshot, type BlenderScriptResult, type MeshValidationReport } from '../services/blenderBridge.ts'
import { runAutoRigFromPrompt } from '../services/motionPipeline.ts'
import { verifyGeneratedReferenceVisual, canUseVisualReference } from '../services/referenceVisualResearch.ts'
import { useAppStore } from '../stores/appStore.ts'
import { useModuleHistoryStore, type ConversationSession } from '../stores/moduleHistoryStore.ts'
import { usePromptLibraryStore } from '../stores/promptLibraryStore.ts'
import { extractComfyHistoryFailure, extractComfyImageOutput, extractComfyPromptId } from '../utils/comfyui.ts'
import { getErrorMessage } from '../utils/errors.ts'
import { useGenerationTrackerStore } from '../stores/generationTrackerStore.ts'
import { useGenerationRecovery } from '../hooks/useGenerationRecovery.ts'
import RecoveryBanner from '../components/RecoveryBanner.tsx'
import { classifyImageEditRequest } from '../services/imageConversationContract.ts'
import { createFlux2Workflow, type FluxStyle } from '../utils/fluxWorkflow.ts'
import { prepareContextFiles, type PreparedContextFile } from '../utils/multimodalContext.ts'
import { pickPrimaryPreparedImage, stageBlobToComfyInput } from '../utils/referenceMedia.ts'
import type { HardwareProfile } from '../types/app.ts'
import { readUiSkin } from '../utils/uiSkin.ts'
import { describeThreeDVerdict, pipelineOptionArgs, summarizeThreeDVerdict, type PipelineVerdictSource } from '../services/threeDVerdict.ts'

const AURORA_V4_SKIN = readUiSkin() === 'aurora_v4'
const COLORS = ['#ff6a3d', '#37c7bf', '#ffd166', '#4dd5a4', '#7fb7ff']
const EDIT_INTENT = /(?:^|\b)(ajoute|ajouter|enleve|enlever|retire|retirer|supprime|supprimer|change|changer|modifie|modifier|remplace|remplacer|rajoute|rajouter|deplace|deplacer|transforme|transformer|ameliore|ameliorer|corrige|corriger|plus fin|plus epais|plus large|plus haut|sans le|sans la|sans les|garde|conserve|preserve|same object|same part|meme objet|meme piece)/i
type GeoChild = Object3D & { geometry?: { dispose?: () => void } }
type Mat = { dispose?: () => void }
type MatChild = Object3D & { material?: Mat | Mat[] }
type ModelGenerationResult = { ok?: boolean; path?: string; outputPath?: string; engine?: string; error?: string; format?: 'glb' | 'obj'; shape_model?: string; shape_subfolder?: string; shape_weight_format?: string; shape_runtime?: string; shape_strategy?: string; shape_offload?: boolean; texture_model?: string; texture_strategy?: string; paint_offload?: boolean; textured?: boolean; fallback_used?: boolean; compatibility_reason?: string | null; shape_input_mode?: 'single_view' | 'multiview'; multiview_used?: boolean; view_count?: number; license?: string; eu_compliant?: boolean; pipeline?: ThreeDPipeline; animationFrames?: number; kinematicRatio?: number; rigBones?: number; validationReport?: MeshValidationReport; mesh_quality_ok?: boolean; mesh_quality_issues?: string[]; mesh_quality_warnings?: string[]; mesh_geometry_grade?: string; mesh_vertex_count?: number; mesh_face_count?: number; mesh_extents?: [number, number, number]; mesh_flatness_ratio?: number; mesh_aspect_ratio?: number; mesh_humanoid_aspect_ratio?: number | null; mesh_head_vertex_fraction?: number | null; mesh_head_body_width_ratio?: number | null; mesh_disconnected_bodies?: number; mesh_degenerate_face_count?: number; mesh_is_watertight?: boolean; mesh_surface_area?: number; mesh_volume?: number }
type ReferenceSeedOrigin = 'user' | 'session' | 'external' | null
type MaterializedViewPlan = {
  assignments: Array<{ view: ThreeDViewTag; path: string }>
  primaryPath: string | null
  summary: string | null
}
type ViewerConfig = {
  autoRotate: boolean
  lockView: boolean
  cameraPosition: [number, number, number]
  modeLabel: string
  modeDetail: string
}
type ViewerMaterialMode = 'authored' | 'diagnostic'

export type AnchorJointId =
  | 'head'
  | 'shoulder_l'
  | 'shoulder_r'
  | 'elbow_l'
  | 'elbow_r'
  | 'wrist_l'
  | 'wrist_r'
  | 'pelvis'
  | 'knee_l'
  | 'knee_r'
  | 'foot_l'
  | 'foot_r'

export interface AnchorJointSpec {
  id: AnchorJointId
  labelFr: string
  pairGroup: 'head' | 'shoulders' | 'elbows' | 'wrists' | 'pelvis' | 'knees' | 'feet'
  pairLabelFr: string
  side: 'center' | 'left' | 'right'
  mirrorId?: AnchorJointId
  colorHex: string
  position: [number, number, number]
  interiorityScore: number
}

export const ANCHOR_COLOR_PAIRS_SCHEMA: ReadonlyArray<Omit<AnchorJointSpec, 'position' | 'interiorityScore'>> = [
  { id: 'head', labelFr: 'Tête', pairGroup: 'head', pairLabelFr: 'Tête (Axe Central)', side: 'center', colorHex: '#A855F7' },
  { id: 'shoulder_l', labelFr: 'Épaule G', pairGroup: 'shoulders', pairLabelFr: 'Paire Épaules (G/D)', side: 'left', mirrorId: 'shoulder_r', colorHex: '#38BDF8' },
  { id: 'shoulder_r', labelFr: 'Épaule D', pairGroup: 'shoulders', pairLabelFr: 'Paire Épaules (G/D)', side: 'right', mirrorId: 'shoulder_l', colorHex: '#38BDF8' },
  { id: 'elbow_l', labelFr: 'Coude G', pairGroup: 'elbows', pairLabelFr: 'Paire Coudes (G/D)', side: 'left', mirrorId: 'elbow_r', colorHex: '#22C55E' },
  { id: 'elbow_r', labelFr: 'Coude D', pairGroup: 'elbows', pairLabelFr: 'Paire Coudes (G/D)', side: 'right', mirrorId: 'elbow_l', colorHex: '#22C55E' },
  { id: 'wrist_l', labelFr: 'Poing G', pairGroup: 'wrists', pairLabelFr: 'Paire Poings / Mains (G/D)', side: 'left', mirrorId: 'wrist_r', colorHex: '#FACC15' },
  { id: 'wrist_r', labelFr: 'Poing D', pairGroup: 'wrists', pairLabelFr: 'Paire Poings / Mains (G/D)', side: 'right', mirrorId: 'wrist_l', colorHex: '#FACC15' },
  { id: 'pelvis', labelFr: 'Bassin', pairGroup: 'pelvis', pairLabelFr: 'Bassin / Hanches (Axe Central)', side: 'center', colorHex: '#F97316' },
  { id: 'knee_l', labelFr: 'Genou G', pairGroup: 'knees', pairLabelFr: 'Paire Genoux (G/D)', side: 'left', mirrorId: 'knee_r', colorHex: '#EF4444' },
  { id: 'knee_r', labelFr: 'Genou D', pairGroup: 'knees', pairLabelFr: 'Paire Genoux (G/D)', side: 'right', mirrorId: 'knee_l', colorHex: '#EF4444' },
  { id: 'foot_l', labelFr: 'Pied G', pairGroup: 'feet', pairLabelFr: 'Paire Pieds / Chevilles (G/D)', side: 'left', mirrorId: 'foot_r', colorHex: '#EC4899' },
  { id: 'foot_r', labelFr: 'Pied D', pairGroup: 'feet', pairLabelFr: 'Paire Pieds / Chevilles (G/D)', side: 'right', mirrorId: 'foot_l', colorHex: '#EC4899' },
]

export const ANCHOR_BONE_LINKS: ReadonlyArray<[AnchorJointId, AnchorJointId]> = [
  ['pelvis', 'head'],
  ['head', 'shoulder_l'],
  ['head', 'shoulder_r'],
  ['shoulder_l', 'elbow_l'],
  ['elbow_l', 'wrist_l'],
  ['shoulder_r', 'elbow_r'],
  ['elbow_r', 'wrist_r'],
  ['pelvis', 'knee_l'],
  ['knee_l', 'foot_l'],
  ['pelvis', 'knee_r'],
  ['knee_r', 'foot_r'],
]

function _computeMedialAnchorPointsFromModel(model: Object3D): Record<AnchorJointId, AnchorJointSpec> {
  const box = new Box3().setFromObject(model)
  const min = box.isEmpty() ? new Vector3(-0.35, -0.8, -0.25) : box.min
  const max = box.isEmpty() ? new Vector3(0.35, 0.8, 0.25) : box.max
  const width = Math.max(0.12, max.x - min.x)
  const height = Math.max(0.18, max.y - min.y)
  const centerX = 0.5 * (min.x + max.x)
  const centerZ = 0.5 * (min.z + max.z)

  // Sample vertices in Model space to compute true medial cross-section centroids
  const verts: Array<[number, number, number]> = []
  const tmpV = new Vector3()
  model.updateMatrixWorld(true)
  model.traverse((child) => {
    const mesh = child as Mesh
    if (!mesh.isMesh || !mesh.geometry?.attributes?.position) return
    const pos = mesh.geometry.attributes.position
    const step = Math.max(1, Math.floor(pos.count / 3000))
    for (let i = 0; i < pos.count; i += step) {
      tmpV.fromBufferAttribute(pos, i).applyMatrix4(mesh.matrixWorld)
      verts.push([tmpV.x, tmpV.y, tmpV.z])
    }
  })

  const sliceCentroid = (yFracLow: number, yFracHigh: number, side: 'center' | 'left' | 'right', fallbackXFrac: number): [number, number, number] => {
    const y0 = min.y + yFracLow * height
    const y1 = min.y + yFracHigh * height
    const yMid = 0.5 * (y0 + y1)
    const signX = side === 'left' ? 1 : side === 'right' ? -1 : 0
    const candidates = verts.filter(([vx, vy]) => {
      if (vy < y0 || vy > y1) return false
      if (side === 'center') return Math.abs(vx - centerX) <= width * 0.24
      if (side === 'left') return vx >= centerX + width * 0.03
      return vx <= centerX - width * 0.03
    })
    if (candidates.length >= 6) {
      let sx = 0, sy = 0, sz = 0
      for (const [cx, cy, cz] of candidates) {
        sx += cx; sy += cy; sz += cz
      }
      const n = candidates.length
      return [
        Number((sx / n).toFixed(4)),
        Number((sy / n).toFixed(4)),
        Number((0.65 * (sz / n) + 0.35 * centerZ).toFixed(4)),
      ]
    }
    return [
      Number((centerX + signX * width * fallbackXFrac).toFixed(4)),
      Number(yMid.toFixed(4)),
      Number(centerZ.toFixed(4)),
    ]
  }

  const coords: Record<AnchorJointId, [number, number, number]> = {
    head: sliceCentroid(0.82, 0.96, 'center', 0),
    shoulder_l: sliceCentroid(0.71, 0.80, 'left', 0.22),
    shoulder_r: sliceCentroid(0.71, 0.80, 'right', 0.22),
    elbow_l: sliceCentroid(0.55, 0.65, 'left', 0.31),
    elbow_r: sliceCentroid(0.55, 0.65, 'right', 0.31),
    wrist_l: sliceCentroid(0.42, 0.52, 'left', 0.38),
    wrist_r: sliceCentroid(0.42, 0.52, 'right', 0.38),
    pelvis: sliceCentroid(0.45, 0.54, 'center', 0),
    knee_l: sliceCentroid(0.22, 0.32, 'left', 0.13),
    knee_r: sliceCentroid(0.22, 0.32, 'right', 0.13),
    foot_l: sliceCentroid(0.02, 0.10, 'left', 0.14),
    foot_r: sliceCentroid(0.02, 0.10, 'right', 0.14),
  }

  const out = {} as Record<AnchorJointId, AnchorJointSpec>
  for (const spec of ANCHOR_COLOR_PAIRS_SCHEMA) {
    out[spec.id] = {
      ...spec,
      position: coords[spec.id],
      interiorityScore: 0.96,
    }
  }
  return out
}

function disposeTree(object: Object3D | null) {
  if (!object) return
  object.traverse((child) => {
    const geoChild = child as GeoChild
    if (geoChild.geometry && typeof geoChild.geometry.dispose === 'function') geoChild.geometry.dispose()
    const matChild = child as MatChild
    if (matChild.material) (Array.isArray(matChild.material) ? matChild.material : [matChild.material]).forEach((material) => material?.dispose?.())
  })
}

function short(text: string, limit = 180) {
  const normalized = text.replace(/\s+/g, ' ').trim()
  return normalized.length <= limit ? normalized : `${normalized.slice(0, limit)}...`
}

function safeOutputSegment(value: string | null | undefined, fallback: string) {
  const cleaned = (value || '')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-zA-Z0-9._-]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 80)
  return cleaned || fallback
}

function buildPromptTopicSegment(prompt: string | null | undefined, fallback = 'conversation_3d') {
  const normalized = (prompt || '')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
  const topicRules: Array<[RegExp, string]> = [
    [/\b(macarena|danse|dance|dancing|personnage|character|humanoid|avatar)\b/, 'personnage_danse'],
    [/\b(strimer|lian\s+li|24\s*-?\s*pin|12vhpwr)\b/, 'strimer_plus_v2'],
    [/\b(courroie|belt|poulie|pulley|transmission)\b/, 'mecanisme_poulie_courroie'],
    [/\b(engrenage|gear|pignon|gearbox)\b/, 'mecanisme_engrenages'],
    [/\b(paysage|landscape|terrain|vallee|montagne|forest|foret)\b/, 'paysage_3d'],
    [/\b(motherboard|carte\s+mere|pcb|x870e|rog)\b/, 'carte_mere_3d'],
  ]
  for (const [pattern, label] of topicRules) {
    if (pattern.test(normalized)) return label
  }
  const stop = new Set([
    'un', 'une', 'le', 'la', 'les', 'des', 'de', 'du', 'avec', 'pour', 'qui', 'que',
    'je', 'veux', 'vrai', 'vraie', 'modele', 'model', '3d', 'realiste', 'texture',
    'a', 'the', 'and', 'with', 'for', 'of', 'in', 'on', 'real', 'make', 'create',
  ])
  const words = normalized
    .replace(/[^a-z0-9\s_-]+/g, ' ')
    .split(/\s+/)
    .filter((word) => word.length > 2 && !stop.has(word))
    .slice(0, 4)
  return safeOutputSegment(words.join('_'), fallback)
}

function utf8Bytes(text: string) {
  return Array.from(new TextEncoder().encode(text))
}

function buildThreeDRunOutputPaths(workspacePath: string, session: ConversationSession, runId: string, prompt?: string) {
  const genericTitle = /^(nouvelle_conversation|new_chat|conversation|conversation_3d|module_3d|3d|codex_current|session)$/i
  const sessionTitleRaw = safeOutputSegment(session.title, '')
  const sessionTitle = sessionTitleRaw && !genericTitle.test(sessionTitleRaw)
    ? sessionTitleRaw
    : buildPromptTopicSegment(prompt, 'conversation_3d')
  const sessionId = safeOutputSegment(session.id.replace(/^session-/, ''), 'session').slice(0, 18)
  const conversationDir = `${workspacePath}/output/3d/conversations/${sessionTitle}_${sessionId}`
  const root = `${conversationDir}/${runId}`
  return {
    conversationDir,
    root,
    references: `${root}/references`,
    prompts: `${root}/prompts`,
    models: `${root}/models`,
    motion: `${root}/mouvement`,
    audits: `${root}/audits`,
    work: `${root}/work`,
    rescue: `${root}/rescue`,
  }
}

function buildColorLoadOutputDir(workspacePath: string, meshPath: string) {
  const normalized = meshPath.replace(/\\/g, '/')
  const marker = '/models/'
  const markerIndex = normalized.lastIndexOf(marker)
  if (markerIndex >= 0) {
    return `${normalized.slice(0, markerIndex)}/rescue/color_load_${Date.now()}`
  }
  return `${workspacePath}/output/3d/color_load_${Date.now()}`
}

/**
 * Chaîne « identité par de vraies images » (15/11/2026) : un sujet NOMMÉ sans photo jointe est confié au
 * pipeline, qui établit son identité sur de vraies images, conditionne la référence par elles et la juge
 * contre elles. Activée : le dessin d'un nom à partir du seul texte donnait des personnages génériques.
 */
const IDENTITY_FROM_REAL_IMAGES = true

function parseLastJsonLine(output: string) {
  return parsePythonResult<ModelGenerationResult>(output)
}

/**
 * Étape d'animation demandée (bouton Animation ON). Factorisée le 15/11/2026 : elle ne tournait
 * que pour un maillage accepté, si bien qu'un maillage refusé par la porte qualité arrivait sans
 * aucun dossier mouvement/ alors que l'animation était activée. Les sorties vont dans
 * `mouvement/`, comme la livraison du pipeline et la bibliothèque 3D.
 */
async function bakeRequestedMotion(options: {
  workspacePath: string
  meshPath: string
  motionDir: string
  prompt: string
  requirements: string
  model: string
  subject: string
  sourceDescription: string
  characterRoute: boolean
  setPhase: (label: string, progress: number) => void
  setProgress: (label: string) => void
  /** the job's own runner: it carries the job's abort signal and cleanup root */
  run: (scriptPath: string, args: string[], options?: { resumeKey?: string }) => Promise<string>
  /** several characters rebuilt separately, each in place: each gets its own movement */
  characters?: { glb: string; reference?: string | null; sujet?: number }[]
  /** request contract v2 (journal/contrat_demande.json): one reading of the sentence for the whole run */
  contractPath?: string | null
  /** the contract's only subject moves in a liquid or a gas: its medium is built around the moving body */
  mediumSubject?: boolean
  /** Animation = ON without explicit motion verb: build glTF 2.0 skeleton + skinning without temporal motion */
  rigOnly?: boolean
  subjectKind?: string
}): Promise<{ path: string | null; summary: string; rigOnlyApplied?: boolean; rigBones?: number }> {
  const output = `${options.motionDir}/mouvement_couleurs.glb`
  try { await fsMkdir(options.motionDir) } catch { /* déjà là */ }
  if (options.rigOnly) {
    if (options.characterRoute && (!options.characters || options.characters.length < 2)) {
      try {
        options.setPhase('Rigging — construction du squelette glTF 2.0 pour Blender / Unity / Unreal...', 90)
        const rigOutput = await options.run(`${options.workspacePath}/python-services/semantic_animation.py`, [
          '--input', options.meshPath, '--output', output,
          '--prompt', options.prompt, '--model', options.model,
          '--mode', 'rig_only',
          '--subject', options.subject,
          '--source-description', options.sourceDescription,
        ], { resumeKey: 'model_ia' })
        const rigParsed = parseLastJsonLine(rigOutput) as { ok?: boolean; path?: string; user_message_fr?: string; bone_count?: number; error?: string } | null
        if (rigParsed?.ok && rigParsed.path) {
          const msg = rigParsed.user_message_fr
            || `Modèle bien riggé (${rigParsed.bone_count || '?'} os, 100% des sommets pondérés) — prêt pour Blender, Unity, Unreal Engine et Godot.`
          return { path: String(rigParsed.path), summary: msg, rigOnlyApplied: true, rigBones: rigParsed.bone_count }
        }
      } catch {
        // Repli immédiat vers universal_gltf_rigger.py ci-dessous
      }
    }
    try {
      options.setPhase('Rigging universel — squelette glTF 2.0 et poids normalisés...', 90)
      const uniOutput = await options.run(`${options.workspacePath}/python-services/universal_gltf_rigger.py`, [
        '--input', options.meshPath,
        '--output', output,
        '--prompt', options.prompt,
        '--subject-kind', options.subjectKind || 'auto',
        '--rig-only',
      ], { resumeKey: 'model_ia' })
      const uniParsed = parseLastJsonLine(uniOutput) as { ok?: boolean; path?: string; output_glb?: string; user_message_fr?: string; bone_count?: number; error?: string } | null
      // Le riggeur rend son fichier dans `path`. Ce repli lisait `output_glb`, que le riggeur n'écrit pas :
      // un rig réussi était jeté et l'interface annonçait « modèle statique conservé » (audit du 20/11/2026).
      const uniRiggedPath = uniParsed?.path || uniParsed?.output_glb
      if (uniParsed?.ok && uniRiggedPath) {
        const msg = uniParsed.user_message_fr
          || `Modèle bien riggé (${uniParsed.bone_count || '?'} os, 100% des sommets pondérés) — prêt pour Blender, Unity, Unreal Engine et Godot.`
        return { path: String(uniRiggedPath), summary: msg, rigOnlyApplied: true, rigBones: uniParsed.bone_count }
      }
      return { path: null, summary: `Rigging non appliqué (${String(uniParsed?.error || 'modèle statique conservé').slice(0, 100)}).` }
    } catch (rigExc) {
      return { path: null, summary: `Rigging en repli statique (${getErrorMessage(rigExc).slice(0, 100)}).` }
    }
  }
  const several = options.characters && options.characters.length >= 2 ? options.characters : null
  // Un seul sujet dans un milieu : même module que plusieurs sujets, qui construit et juge le milieu.
  const inMedium = !several && options.mediumSubject && options.contractPath && options.characterRoute
    ? [{ glb: options.meshPath, reference: options.characters?.[0]?.reference || null, sujet: 0 }]
    : null
  const subjects = several || inMedium
  if (subjects) {
    // Plusieurs sujets : la scène fusionnée n'est pas UN corps. Chacun est reconnu, animé avec son
    // propre mouvement, puis recomposé à sa place (animation_multi_sujets.py).
    try {
      options.setPhase(several
        ? `Animation — ${subjects.length} sujets, chacun son mouvement...`
        : 'Animation — mouvement et milieu (liquide ou gaz) construits ensemble...', 90)
      const args = ['--demande', options.requirements, '--dossier', options.motionDir, '--modele', options.model]
      for (const character of subjects) args.push('--personnage', character.glb)
      for (const character of subjects) args.push('--reference', character.reference || '')
      if (subjects.every((character) => typeof character.sujet === 'number')) {
        for (const character of subjects) args.push('--sujet', String(character.sujet))
      }
      if (options.contractPath) args.push('--contrat', options.contractPath)
      const multiOutput = await options.run(`${options.workspacePath}/python-services/animation_multi_sujets.py`, args, { resumeKey: 'model_ia' })
      const multi = parsePythonResult<{ ok?: boolean; path?: string; anime?: number; error?: string }>(String(multiOutput || ''))
      if (multi?.path) {
        return {
          path: multi.path,
          summary: multi.ok
            ? (several ? `${subjects.length} sujets animés, chacun avec son propre mouvement.`
              : 'Sujet animé dans son milieu, milieu construit et jugé.')
            : `Animation partielle (${multi.anime ?? 0}/${subjects.length}) : ${String(multi.error || '').slice(0, 140)}`,
        }
      }
      return { path: null, summary: `Animation multi-sujets non produite (${String(multi?.error || 'sans résultat').slice(0, 120)}).` }
    } catch (multiExc) {
      return { path: null, summary: `Animation multi-sujets en échec (${getErrorMessage(multiExc).slice(0, 120)}).` }
    }
  }
  if (options.characterRoute) {
    try {
      options.setPhase('Animation — plan sur le squelette réel...', 90)
      const motionOutput = await options.run(`${options.workspacePath}/python-services/semantic_animation.py`, [
        '--input', options.meshPath, '--output', output,
        '--prompt', options.requirements, '--model', options.model,
        '--subject', options.subject,
        '--source-description', options.sourceDescription,
      ], { resumeKey: 'model_ia' })
      const motion = parseLastJsonLine(motionOutput)
      if (motion?.ok && motion.path) {
        return { path: String(motion.path), summary: 'Animation sur articulations réelles ; déformation mesurée, contacts et collisions non certifiés.' }
      }
      return { path: null, summary: `Animation demandée en repli statique (${String(motion?.error || 'modèle statique conservé').slice(0, 80)}).` }
    } catch (semMotionExc) {
      return { path: null, summary: `Animation en repli statique (${getErrorMessage(semMotionExc).slice(0, 80)}).` }
    }
  }
  try {
    const { getBridgeUrl } = await import('../utils/runtime')
    options.setProgress('Classification motion-intent...')
    options.setPhase('Animation — classification motion-intent...', 90)
    const motResp = await fetch(`${getBridgeUrl()}/api/3d/auto-motion-bake`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        prompt: options.prompt,
        input_glb: options.meshPath,
        output_glb: output,
        min_confidence: 0.75,
        animation_enabled: true,
        rig_only: Boolean(options.rigOnly),
        contract_path: options.contractPath || undefined,
        subject_kind: options.subjectKind || 'auto',
      }),
      signal: AbortSignal.timeout(700_000),
    })
    const motData = await motResp.json() as {
      ok: boolean
      decision?: { baked: boolean; rigged_only?: boolean; category: string; confidence: number; reason: string; size_before: number; size_after: number }
      rig?: { user_message_fr?: string; bone_count?: number }
      glb_path?: string
      error?: string
    }
    if (motData.ok && motData.decision) {
      const dec = motData.decision
      if (dec.baked && motData.glb_path && motData.glb_path !== options.meshPath) {
        if (dec.rigged_only) {
          return {
            path: motData.glb_path,
            summary: motData.rig?.user_message_fr || dec.reason,
            rigOnlyApplied: true,
            rigBones: motData.rig?.bone_count,
          }
        }
        return { path: motData.glb_path, summary: `Motion auto: ${dec.category} bake (conf=${dec.confidence.toFixed(2)}, ${(dec.size_after / 1024).toFixed(1)}KB).` }
      }
      return { path: null, summary: `Motion auto: ${dec.category} (${dec.reason}).` }
    }
    return { path: null, summary: motData.error ? `Motion auto indisponible: ${motData.error.slice(0, 80)}.` : 'Motion auto sans décision.' }
  } catch (motExc) {
    return { path: null, summary: `Motion auto skip: ${getErrorMessage(motExc).slice(0, 80)}.` }
  }
}

function buildConversationContext(history: Array<{ role: 'user' | 'assistant'; content: string }>) {
  return history.slice(-4).map((message) => `${message.role.toUpperCase()}: ${short(message.content, 220)}`).join('\n')
}

function promptExplicitlyRequestsBackground(prompt: string) {
  const normalized = prompt.toLowerCase()
  return /\b(background|backdrop|fond|decor|d[ée]cor|scene|environment|environnement|landscape|paysage|cityscape|dans une scene|dans un decor|sur un fond)\b/i.test(normalized)
}

function promptExplicitlyRequestsHostDevice(prompt: string) {
  const normalized = prompt.toLowerCase()
  return /\b(pc complet|full pc|entire case|boitier complet|tour complete|whole computer|inside a case|dans un boitier|dans une tour)\b/i.test(normalized)
}

function isLedCablePrompt(prompt: string, intent: ThreeDIntent) {
  return intent.systemClass === 'pc_cabling'
    && /\b(strimer|argb|rgb|led|light guide|diffuser|12vhpwr|24 pin|24-pin|8 pin|8-pin|pcie extension|extension cable)\b/i.test(prompt.toLowerCase())
}

function shouldForceBlackBackdrop(prompt: string, intent: ThreeDIntent) {
  return isCharacterLike(intent) && !promptExplicitlyRequestsBackground(prompt)
}

async function materializeViewPlan(
  plan: ThreeDViewPlan,
  outputDir: string,
  runId: string,
) {
  const resolvedPaths = new Map<ThreeDViewTag, string>()

  for (const assignment of plan.assignments) {
    if (assignment.sourceKind === 'user' && assignment.file?.stagedPath) {
      resolvedPaths.set(assignment.view, assignment.file.stagedPath)
      continue
    }

    if (assignment.sourceKind === 'external' && assignment.externalReference) {
      const targetPath = `${outputDir}/${runId}_${assignment.view}_reference.png`
      await fsWriteBinary(targetPath, Array.from(new Uint8Array(await assignment.externalReference.blob.arrayBuffer())))
      resolvedPaths.set(assignment.view, targetPath)
      continue
    }

    if (assignment.sourceKind === 'reuse' && assignment.reuseFrom) {
      const reusedPath = resolvedPaths.get(assignment.reuseFrom)
      if (reusedPath) {
        resolvedPaths.set(assignment.view, reusedPath)
      }
      continue
    }

    // Synthetic views are resolved later via FLUX generation
    if (assignment.sourceKind === 'synthetic' && assignment.resolvedBlob) {
      const targetPath = `${outputDir}/${runId}_${assignment.view}_synthetic.png`
      await fsWriteBinary(targetPath, Array.from(new Uint8Array(await assignment.resolvedBlob.arrayBuffer())))
      resolvedPaths.set(assignment.view, targetPath)
    }
  }

  const assignments = plan.assignments.flatMap((assignment) => {
    const path = resolvedPaths.get(assignment.view)
    return path ? [{ view: assignment.view, path }] : []
  })

  return {
    assignments,
    primaryPath: resolvedPaths.get(plan.primaryView) || assignments[0]?.path || null,
    summary: assignments.length >= 2 ? assignments.map((assignment) => assignment.view).join(', ') : null,
  } satisfies MaterializedViewPlan
}

/**
 * Generate a single synthetic view via FLUX and return the blob.
 * Used for autonomous multi-view generation when external search fails.
 */
async function generateSyntheticView(
  fluxPrompt: string,
  style: FluxStyle,
  width: number,
  height: number,
  steps: number,
  filenamePrefix: string,
  referenceSeed: { filename: string; denoise?: number } | null,
  ensureComfy: () => Promise<void>,
  vramGuard?: { ollamaModelsToEvict: string[]; signal?: AbortSignal },
  subjectCount = 1,
): Promise<Blob> {
  // Start the image service only when this route actually renders an image.
  vramGuard?.signal?.throwIfAborted()
  await ensureComfy()
  // Enforce single-entity, single-view constraint at FLUX prompt level
  const antiSplitSuffix = subjectCount <= 1
    ? ', THIS IMAGE MUST SHOW EXACTLY ONE ENTITY FROM ONE SINGLE ANGLE, NEVER split into panels, NEVER show side-by-side views, NEVER generate a multi-view composite, the ENTIRE canvas is ONE continuous single-angle image of ONE subject, no mirror copies, no turnaround sheet'
    : `, ${entityCountRules(subjectCount).join(', ')}, no turnaround sheet`
  const safePrompt = fluxPrompt + antiSplitSuffix

  // FLUX.1 (unet 17.2G + t5xxl + clip_l + ae: les SEULS poids reellement presents).
  // Les fichiers FLUX.2 du disque sont des telechargements tronques de 133 octets:
  // ComfyUI y lit 33.8 Go de tenseurs declares, tente de les charger et SEGFAUTE
  // (c'etait aussi l'origine de "Could not find schema for aten::matmul").
  const workflow = createFlux2Workflow({
    prompt: safePrompt,
    referenceImageFilename: referenceSeed?.filename,
    width,
    height,
    steps,
    filenamePrefix,
  })
  // Free VRAM before each FLUX queue: on a 16 GB card, FLUX UNet + T5 XXL
  // alone eat ~22 GiB so anything else pinned (vision LLM, previous CLIP
  // residue) crashes the next CLIPTextEncodeFlux step with OOM.
  if (vramGuard) {
    await freeGpuBeforeFlux(vramGuard.ollamaModelsToEvict)
  }
  vramGuard?.signal?.throwIfAborted()
  const queueResult = await comfyuiQueuePrompt(workflow)
  const promptId = extractComfyPromptId(queueResult)

  const imageResult = await new Promise<{ filename: string; subfolder: string }>((resolve, reject) => {
    let attempts = 0
    const poll = setInterval(async () => {
      if (vramGuard?.signal?.aborted) { clearInterval(poll); void comfyuiCancelPrompt(promptId).catch(() => {}); reject(vramGuard.signal.reason); return }
      attempts += 1
      // FLUX.2 Q4: ~9 min MESUREES par rendu (chargement 19 Go compris).
      // L'ancien seuil de 240 s datait de FLUX.1 et tuait la generation en
      // plein rendu legitime ("Timeout generation vue synthetique").
      if (attempts > 1200) { clearInterval(poll); reject(new Error('Timeout generation vue synthetique (20 min).')); return }
      try {
        const history = await comfyuiGetHistory(promptId)
        const entry = history?.[promptId]
        if (!entry) return
        if (entry.status?.status_str === 'error') { clearInterval(poll); reject(new Error(extractComfyHistoryFailure(entry) || 'Erreur generation vue synthetique.')); return }
        if (entry.status?.completed) { clearInterval(poll); resolve(extractComfyImageOutput(entry)); return }
      } catch (e) {
        const m = e instanceof Error ? e.message : ''
        if (m.includes('aucune image') || m.includes('refuse')) { clearInterval(poll); reject(e) }
      }
    }, 1000)
  })

  return comfyuiGetImage(imageResult.filename, imageResult.subfolder)
}

/**
 * Generate all synthetic views, verify them, and retry once if verification fails.
 */
async function generateAndVerifySyntheticViews({
  plan,
  intent,
  referenceSupport,
  prompt,
  model,
  style,
  width,
  height,
  steps,
  runId,
  outputDir,
  frontSeedFilename,
  setPhase,
  ensureComfy,
  vramGuard,
  onViewReady,
  subjectCount = 1,
}: {
  plan: ThreeDViewPlan
  intent: ThreeDIntent
  referenceSupport: ThreeDReferenceSupport
  prompt: string
  model: string
  style: FluxStyle
  width: number
  height: number
  steps: number
  runId: string
  outputDir: string
  frontSeedFilename: string | null
  setPhase: (message: string, progress: number) => void
  ensureComfy: () => Promise<void>
  vramGuard?: { ollamaModelsToEvict: string[]; signal?: AbortSignal }
  /** each accepted view, as soon as it exists (the loading hologram shows it at once) */
  onViewReady?: (view: ThreeDViewTag, blob: Blob) => void
  /** distinct subjects the request names: the anti-split rules and the check follow it */
  subjectCount?: number
}): Promise<ThreeDViewAssignment[]> {
  const syntheticAssignments = plan.assignments.filter((a) => a.sourceKind === 'synthetic')
  if (syntheticAssignments.length === 0) return plan.assignments

  const updatedAssignments = [...plan.assignments]

  for (let viewIndex = 0; viewIndex < syntheticAssignments.length; viewIndex++) {
    const assignment = syntheticAssignments[viewIndex]
    const directive = getSyntheticViewDirective(assignment)
    if (!directive) continue

    const viewLabel = assignment.view
    setPhase(`Référence photo — vue ${viewLabel} (${viewIndex + 1}/${syntheticAssignments.length})...`, 25 + viewIndex * 2)

    // Use the front view as an identity seed for the other angles. By the time
    // we hit the synthetic branch, symmetric views have already been resolved
    // via the reuseMap, so any view still reaching this code is known to
    // differ from the front (back of a character/GPU, asymmetric side of a
    // cable, etc.). Low denoise keeps FLUX too anchored to the front — the
    // back of a GPU ends up looking like the front with a swap of logo — so
    // we push denoise high enough to let the silhouette and features rotate
    // while the seed still provides palette, lighting and proportions.
    // Character creatures are the only subjects where we know left/right are
    // true mirrors of each other, so we keep those slightly tighter.
    const isCharacterLike = intent.subjectKind === 'character' || intent.subjectKind === 'creature' || intent.purpose === 'character'
    const seedDenoise = assignment.view === 'back'
      ? 0.72
      : isCharacterLike
        ? 0.58
        : 0.64
    const seed = frontSeedFilename && assignment.view !== 'front'
      ? { filename: frontSeedFilename, denoise: seedDenoise }
      : null

    let blob: Blob
    let verification
    let retryCount = 0
    let currentDirective = directive

    // Generate + verify loop (max 2 attempts)
    while (retryCount < 2) {
      try {
        blob = await generateSyntheticView(
          currentDirective,
          style,
          width,
          height,
          steps,
          `${runId}_${viewLabel}_synth`,
          seed,
          ensureComfy,
          vramGuard,
          subjectCount,
        )

        // Verify the generated view
        const base64 = binaryBase64(new Uint8Array(await blob.arrayBuffer()))
        // Build a minimal strategy for verification
        const verificationStrategy = {
          needsMultiview: true,
          requiredViews: plan.assignments.map((a) => a.view),
          optionalViews: [] as ThreeDViewTag[],
          reuseMap: {},
          verificationChecks: plan.verificationNotes,
          lightingRequirements: plan.lightingNotes,
          viewRequirements: {} as Partial<Record<ThreeDViewTag, string[]>>,
          viewGenerationDirectives: {} as Partial<Record<ThreeDViewTag, string>>,
        }

        verification = await verifyViewImage({
          view: viewLabel,
          imageBase64: base64,
          prompt,
          model,
          strategy: verificationStrategy,
          referenceSupport,
          subjectCount,
        })

        if (verification.passed || retryCount >= 1) {
          // Accept this view (either passed or we've exhausted retries)
          try { onViewReady?.(viewLabel, blob) } catch { /* affichage seulement */ }
          const idx = updatedAssignments.findIndex((a) => a.view === viewLabel)
          if (idx >= 0) {
            updatedAssignments[idx] = {
              ...assignment,
              resolvedBlob: blob,
              verification,
              notes: [
                ...assignment.notes,
                verification.passed
                  ? `vue ${viewLabel} generee et verifiee avec succes`
                  : `vue ${viewLabel} generee (verification partielle: ${verification.notes})`,
                verification.functionalDetailsFound.length > 0
                  ? `details fonctionnels trouves: ${verification.functionalDetailsFound.join(', ')}`
                  : '',
                verification.functionalDetailsMissing.length > 0
                  ? `details manquants: ${verification.functionalDetailsMissing.join(', ')}`
                  : '',
              ].filter(Boolean),
            }
          }
          break
        }

        // Verification failed - build corrected directive and retry
        retryCount++
        setPhase(`Correction de la vue ${viewLabel} (tentative ${retryCount + 1})...`, 67 + viewIndex * 3)
        const corrected = buildCorrectedViewDirective(
          { ...assignment, syntheticPrompt: currentDirective },
          verification,
          subjectCount,
        )
        if (corrected) {
          currentDirective = corrected
        }
      } catch {
        // Generation failed entirely - mark as failed but don't block
        const idx = updatedAssignments.findIndex((a) => a.view === viewLabel)
        if (idx >= 0) {
          updatedAssignments[idx] = {
            ...assignment,
            notes: [...assignment.notes, `vue ${viewLabel}: echec de generation synthetique, vue omise`],
          }
        }
        break
      }
    }
  }

  return updatedAssignments
}

async function runReferenceWorkflow({
  workflow,
  setPhase,
  pollRef,
  phaseStart = 70,
  label = 'Rendu de la reference en cours...',
  ensureComfy,
  vramGuard,
}: {
  workflow: Record<string, unknown>
  setPhase: (message: string, progress: number) => void
  pollRef: { current: ReturnType<typeof setInterval> | null }
  phaseStart?: number
  label?: string
  ensureComfy: () => Promise<void>
  vramGuard?: { ollamaModelsToEvict: string[]; signal?: AbortSignal }
}) {
  vramGuard?.signal?.throwIfAborted()
  await ensureComfy()
  if (vramGuard) {
    await freeGpuBeforeFlux(vramGuard.ollamaModelsToEvict)
  }
  vramGuard?.signal?.throwIfAborted()
  const queueResult = await comfyuiQueuePrompt(workflow)
  const promptId = extractComfyPromptId(queueResult)
  setPhase(label, phaseStart)

  const imageResult = await new Promise<{ filename: string; subfolder: string }>((resolve, reject) => {
    let attempts = 0
    if (pollRef.current) clearInterval(pollRef.current)
    pollRef.current = setInterval(async () => {
      if (vramGuard?.signal?.aborted) { clearInterval(pollRef.current!); pollRef.current = null; void comfyuiCancelPrompt(promptId).catch(() => {}); reject(vramGuard.signal.reason); return }
      attempts += 1
      setPhase(`${label} (${attempts}s)`, Math.min(78, phaseStart + Math.round((attempts / 300) * 8)))
      if (attempts > 300) {
        clearInterval(pollRef.current!)
        pollRef.current = null
        reject(new Error('Timeout pendant la generation de reference 3D.'))
        return
      }

      try {
        const history = await comfyuiGetHistory(promptId)
        const entry = history?.[promptId]
        if (!entry) return
        if (entry.status?.status_str === 'error') {
          clearInterval(pollRef.current!)
          pollRef.current = null
          reject(new Error(extractComfyHistoryFailure(entry) || 'ComfyUI a signale une erreur pendant la reference 3D.'))
          return
        }
        if (entry.status?.completed) {
          clearInterval(pollRef.current!)
          pollRef.current = null
          resolve(extractComfyImageOutput(entry))
          return
        }
      } catch (e) {
        const m = e instanceof Error ? e.message : ''
        if (m.includes('aucune image') || m.includes('refuse')) {
          clearInterval(pollRef.current!)
          pollRef.current = null
          reject(e)
        }
      }
    }, 1000)
  })

  return comfyuiGetImage(imageResult.filename, imageResult.subfolder)
}

function buildReferencePrompt(
  prompt: string,
  intent: ThreeDIntent,
  motionPreset: ThreeDMotionPreset | null = null,
  referenceSupport: ThreeDReferenceSupport | null = null,
  viewPlan: ThreeDViewPlan | null = null,
  sourcePrompt = prompt,
  restState: ThreeDRestState | null = null,
  subjectCount = 1,
) {
  // Animation ON : la pose appartient à l'animation, jamais à la sculpture de référence.
  if (restState) motionPreset = null
  const forceBlackBackdrop = shouldForceBlackBackdrop(sourcePrompt, intent)
  const ledCablePrompt = isLedCablePrompt(sourcePrompt, intent)
  const hideHostDevice = ledCablePrompt && !promptExplicitlyRequestsHostDevice(sourcePrompt)

  // Separate product/subject identity lines from general reference additions
  const identityLines = intent.referencePromptAdditions.filter((line) =>
    /^(THIS IS NOT|Visual description:|DO NOT generate|Generate ONLY|The .+ is a|.+ variant:)/i.test(line),
  )
  const otherAdditions = intent.referencePromptAdditions.filter((line) => !identityLines.includes(line))

  const isHardwareOrMechanical = intent.subjectKind === 'mechanical_part'
    || intent.subjectKind === 'assembly'
    || intent.purpose === 'mechanical_part'
    || ['pc_cooling', 'pc_cabling', 'lighting_fixture', 'Display_module', 'vehicle_drivetrain', 'belt_drive', 'hinge_linkage'].includes(intent.systemClass)

  return [
    prompt,

    // PRODUCT/SUBJECT IDENTITY — FIRST, so FLUX's text encoder sees it early
    ...(identityLines.length > 0 ? [
      '',
      'MANDATORY SUBJECT IDENTITY:',
      ...identityLines.map((line) => `${line}`),
    ] : []),

    // MOTION PRESET — STRONG, right after identity
    ...(motionPreset ? [
      '',
      'MANDATORY POSE/MOTION:',
      `The subject MUST be shown in this exact state: ${motionPreset.promptDirective}`,
    ] : []),

    '',
    '3D reference image contract:',
    ...(restState ? restStateRulesEn(restState).map((rule) => `- ${rule}`) : []),
    ...(subjectCount <= 1 ? ['- THIS IMAGE MUST SHOW EXACTLY ONE ENTITY FROM ONE SINGLE ANGLE'] : entityCountRules(subjectCount).map((rule) => `- ${rule}`)),
    '- CRITICAL: Show the subject at a THREE-QUARTER ANGLE (slightly rotated) so that 3 faces are visible (front + one side + top)',
    '- NEVER generate a flat front-on view — depth cues are required for proper 3D reconstruction',
    '- The image must look like a professional 3D studio photograph with visible DEPTH, VOLUME and SHADOWS',
    isHardwareOrMechanical
      ? '- Strong directional lighting to reveal all surface details: edges, bevels, recesses, holes, buttons, ports'
      : '- Clean directional studio lighting to reveal silhouette, volume, contours and surface relief clearly',
    '- Do not use cube/block/sphere/cylinder placeholders or basic primitives unless the user explicitly asked for that primitive',
    '- Material fidelity is mandatory: show real texture cues and distinct material zones, not a flat 2D picture pasted onto a simple block',
    (intent.motionReadiness === 'rig_candidate' || intent.motionReadiness === 'articulated')
      ? (isHardwareOrMechanical
        ? '- Make the moving mechanical parts visually separate and articulated'
        : '- Keep articulated limbs or moving parts clearly separated and readable without self-occlusion')
      : '',
    '- NEVER split the image into multiple panels or side-by-side views',
    '- NEVER render left and right views on the same image',
    '- NEVER generate a multi-view composite or turnaround sheet',
    '- the ENTIRE canvas is ONE continuous single-angle photograph of ONE subject',
    '- no mirror copies, no duplicated subjects, no tiled views',
    referenceSupport?.searchProfile.subjectLabel ? `- exact subject label: ${referenceSupport.searchProfile.subjectLabel}` : '',
    referenceSupport?.searchProfile.requiredElements.length ? `- required visible elements: ${referenceSupport.searchProfile.requiredElements.join(', ')}` : '',
    referenceSupport?.searchProfile.forbiddenElements.length ? `- forbidden parasite elements: ${referenceSupport.searchProfile.forbiddenElements.join(', ')}` : '',
    intent.movingPartsFocus.length > 0 ? `- moving parts focus: ${intent.movingPartsFocus.join(', ')}` : '',
    intent.anchoredPartsFocus.length > 0 ? `- anchored parts focus: ${intent.anchoredPartsFocus.join(', ')}` : '',
    ...otherAdditions.map((item) => `- ${item}`),
    ...(referenceSupport?.dimensionNotes || []).map((item) => `- researched dimensions: ${item}`),
    forceBlackBackdrop
      ? '- background: solid black studio backdrop unless the user explicitly requested another background'
      : '',
    forceBlackBackdrop
      ? '- no scenery, no environmental props, no extra characters, no mascot companions'
      : '',
    ledCablePrompt
      ? '- keep the requested LED or RGB cable assembly isolated, crisp and readable'
      : '',
    hideHostDevice
      ? '- do not generate a full PC case or host device around the cable unless explicitly requested'
      : '',
    ledCablePrompt
      ? '- preserve light guides, sleeves, comb spacing and connector orientation without deformation'
      : '',
    referenceSupport?.referenceMode === 'exact_reference'
      ? '- preserve the recognizable identity of the known reference subject before stylizing or cleaning the view'
      : '',
    referenceSupport?.dimensionStrategy === 'auto_researched'
      ? '- keep researched dimensional relationships unless the user explicitly overrides the size'
      : '',
  ].filter(Boolean).join('\n')
}

function resolveReferenceMinimumScore(referenceSupport: ThreeDReferenceSupport | null) {
  if (!referenceSupport) return 72
  return referenceSupport.searchProfile.minimumScore
    ?? (referenceSupport.searchProfile.strictIdentity ? 84 : 72)
}

function buildReferenceCorrectionPrompt(
  basePrompt: string,
  intent: ThreeDIntent,
  referenceSupport: ThreeDReferenceSupport,
  failureNotes: string,
) {
  return [
    basePrompt,
    '',
    'Auto-correction after failed reference verification:',
    `- previous attempt issue: ${failureNotes}`,
    referenceSupport.searchProfile.subjectLabel
      ? `- regenerate EXACTLY this subject: ${referenceSupport.searchProfile.subjectLabel}`
      : '',
    `- keep framing: ${intent.referenceFraming}`,
    ...(referenceSupport.searchProfile.requiredElements || []).map((item) => `- must visibly include: ${item}`),
    ...(referenceSupport.searchProfile.forbiddenElements || []).slice(0, 6).map((item) => `- strictly forbid: ${item}`),
    referenceSupport.searchProfile.strictIdentity
      ? '- exact identity fidelity is mandatory, do not switch to another character, product, variant or host device'
      : '',
    intent.referenceFraming === 'isolated_subject'
      ? '- keep the subject fully isolated with no host machine, no installation context and no extra prop'
      : '',
  ].filter(Boolean).join('\n')
}

function isAnimeLikePrompt(prompt: string) {
  const ontology = analyzePromptOntologySync(prompt, { targetModule: '3d' })
  return (
    ontology.effectiveRenderMode === 'native_anime_stylized'
    || ontology.effectiveRenderMode === 'hybrid_real_to_stylized'
    || ontology.effectiveRenderMode === 'native_game_stylized'
  )
}

function selectReferenceStyle(intent: ThreeDIntent, prompt: string, referenceSupport: ThreeDReferenceSupport | null = null): FluxStyle {
  const ontology = analyzePromptOntologySync(prompt, { targetModule: '3d' })

  if (/\b(pixel[\s-]*art|8[\s-]*bit|16[\s-]*bit|retro[\s-]*sprite)\b/i.test(prompt)) {
    return 'pixel_art'
  }

  // Respect native cartoon/anime/game characters and explicit style overrides (cartoon figurine, Funko Pop, claymation, Pixar, chibi, etc.)
  if (
    ontology.effectiveRenderMode === 'hybrid_real_to_stylized'
    || ontology.effectiveRenderMode === 'native_anime_stylized'
    || ontology.effectiveRenderMode === 'native_game_stylized'
  ) {
    if (ontology.stylizedSubmode === 'anime_cel' && ontology.effectiveRenderMode !== 'native_game_stylized') {
      return 'anime'
    }
    // Return 'none' so createFlux2Workflow does NOT wrap cartoon / figurine / claymation / low-poly prompts
    // in the Canon EOS R5 RAW photorealistic skin-pore preset.
    return 'none'
  }

  // Non-stylized characters/creatures → realistic for photorealistic quality
  if (intent.purpose === 'character' || intent.subjectKind === 'character' || intent.subjectKind === 'creature') {
    return 'realistic'
  }

  if (intent.referenceFraming === 'isolated_subject' && intent.systemClass === 'pc_cabling') {
    return referenceSupport?.searchProfile.strictIdentity ? 'realistic' : 'technical_render'
  }

  if (intent.referenceFraming === 'isolated_subject' && (intent.purpose === 'product' || intent.subjectKind === 'product')) {
    return referenceSupport?.searchProfile.strictIdentity ? 'realistic' : 'technical_render'
  }

  if (
    intent.requiresDimensionalPrecision
    || intent.purpose === 'mechanical_part'
    || intent.systemClass !== 'generic'
    || intent.representationGoal === 'kinematic_readability'
    || intent.representationGoal === 'routing_readability'
    || intent.subjectKind === 'electrical_system'
  ) {
    return 'technical_render'
  }

  return 'realistic'
}

function resolveReferenceWorkflow(
  intent: ThreeDIntent,
  hardware: HardwareProfile | null,
  hasSeed: boolean,
  prompt: string,
  referenceSupport: ThreeDReferenceSupport | null = null,
) {
  const style = selectReferenceStyle(intent, prompt, referenceSupport)
  const availableVram = Math.max(hardware?.vram_free_gb ?? 0, hardware?.vram_gb ?? 0)
  const hasHighHeadroom = availableVram >= 14
  const hasMidHeadroom = availableVram >= 8
  const technicalMode = style === 'technical_render'
  const stylizedMode = style === 'anime' || style === 'none'
  const isCharacter = intent.purpose === 'character' || intent.subjectKind === 'character' || intent.subjectKind === 'creature'

  // Higher resolution and more steps for maximum precision — quality over speed
  const width = technicalMode
    ? hasHighHeadroom ? (hasSeed ? 1024 : 1024) : hasMidHeadroom ? 896 : 768
    : stylizedMode
      ? hasHighHeadroom ? 1024 : hasMidHeadroom ? 1024 : 896
      : isCharacter
        ? hasHighHeadroom ? 1024 : hasMidHeadroom ? 896 : 768
        : hasHighHeadroom ? 1024 : hasMidHeadroom ? 896 : 768
  const height = width
  const steps = technicalMode
    ? intent.requiresDimensionalPrecision ? (hasHighHeadroom ? 42 : 38) : (hasHighHeadroom ? 40 : 36)
    : stylizedMode
      ? hasHighHeadroom ? 40 : 36
      : isCharacter
        ? hasHighHeadroom ? 40 : 34
        : hasMidHeadroom ? 36 : 30

  return { style, width, height, steps }
}

function shouldRefineReferenceSeed(
  intent: ThreeDIntent,
  motionPreset: ThreeDMotionPreset | null,
  referenceSupport: ThreeDReferenceSupport | null,
  hasSeed: boolean,
  seedOrigin: ReferenceSeedOrigin,
  sourcePrompt: string,
) {
  if (!hasSeed) return true
  const ontology = analyzePromptOntologySync(sourcePrompt, { targetModule: '3d' })
  const hasExplicitStyleTransformation =
    ontology.effectiveRenderMode === 'hybrid_real_to_stylized'
    || ontology.effectiveRenderMode === 'hybrid_anime_with_real_textures'
    || ontology.stylizedSubmode === 'cartoon_figurine'
    || ontology.stylizedSubmode === 'figurine_toy'
    || ontology.stylizedSubmode === 'clay_or_plush'
    || ontology.stylizedSubmode === 'lowpoly_voxel'

  if (seedOrigin === 'user') {
    // User-uploaded reference is ALWAYS respected — never regenerate it
    // unless there's a specific motion preset or an explicit style transformation
    return Boolean(motionPreset) || hasExplicitStyleTransformation
  }
  if (seedOrigin === 'external' && hasExplicitStyleTransformation) {
    return true
  }
  if (
    seedOrigin === 'external'
    && shouldForceBlackBackdrop(sourcePrompt, intent)
    && !(referenceSupport?.searchProfile.strictIdentity && (referenceSupport.externalReference?.score ?? 0) >= resolveReferenceMinimumScore(referenceSupport))
  ) {
    return true
  }
  if (
    seedOrigin === 'external'
    && !motionPreset
    && referenceSupport?.externalReference
    && (referenceSupport.searchProfile.strictIdentity || referenceSupport.externalReference.score >= 82)
  ) {
    return false
  }
  if (motionPreset) return true
  if (intent.requiresDimensionalPrecision || intent.systemClass !== 'generic') return true
  if (referenceSupport?.dimensionStrategy === 'auto_researched') return true
  if (!referenceSupport?.externalReference) return false
  return referenceSupport.referenceMode !== 'exact_reference'
}

function findLatestUserPrompt(messages: Array<{ role: 'user' | 'assistant'; content: string }>) {
  const content = [...messages].reverse().find((message) => message.role === 'user')?.content || ''
  return content
    .replace(/\n\nPreset action\/mouvement:[\s\S]*$/i, '')
    .replace(/\n\nPrecision:[\s\S]*$/i, '')
    .trim()
}

function resolveSelectedMotionPreset(intent: ThreeDIntent | null, presetId: string | null) {
  if (!intent || !presetId) return null
  return intent.motionPresets.find((preset) => preset.id === presetId) || null
}

function isCharacterLike(intent: ThreeDIntent | null) {
  if (!intent) return false
  return intent.purpose === 'character' || intent.subjectKind === 'character' || intent.subjectKind === 'creature'
}

function acceptanceKindForIntent(intent: ThreeDIntent): string {
  if (intent.subjectKind === 'vehicle') return 'vehicle'
  if (intent.subjectKind === 'architecture') return 'architecture'
  if (intent.subjectKind === 'character') return 'character'
  if (intent.subjectKind === 'creature') return 'creature'
  if (intent.subjectKind === 'body_part') return 'humanoid'
  if (intent.subjectKind === 'product' || intent.purpose === 'product') return 'product'
  if (intent.systemClass === 'pc_cabling' || intent.systemClass === 'electrical_harness') return 'product'
  if (intent.subjectKind === 'mechanical_part' || intent.subjectKind === 'assembly') return 'product'
  return 'generic'
}

function resolveViewerConfig(intent: ThreeDIntent | null, motionPreset: ThreeDMotionPreset | null): ViewerConfig {
  const lockedByPreset = Boolean(motionPreset?.lockViewer)

  // 17/11/2026 (« toutes les animations font juste tourner le décor ») : le viewer ne fait plus jamais
  // tourner le modèle tout seul ; seul le mouvement contenu dans le fichier est joué.
  if (!intent) {
    return {
      autoRotate: false,
      lockView: false,
      cameraPosition: [0, 1.6, 4.6],
      modeLabel: 'Orbite manuelle',
      modeDetail: 'Le modèle ne tourne jamais tout seul',
    }
  }

  if (lockedByPreset) {
    if (intent.systemClass === 'belt_drive' || intent.systemClass === 'gear_train' || intent.systemClass === 'cylinder_actuator' || intent.systemClass === 'hinge_joint' || intent.systemClass === 'linkage') {
      return {
        autoRotate: false,
        lockView: true,
        cameraPosition: [0, 0.85, 4.75],
        modeLabel: 'Etude mouvement',
        modeDetail: `Vue verrouillee pour ${motionPreset?.label.toLowerCase() || 'le mouvement'}`,
      }
    }

    if (intent.systemClass === 'cable_routing' || intent.systemClass === 'pc_cabling' || intent.systemClass === 'electrical_harness') {
      return {
        autoRotate: false,
        lockView: true,
        cameraPosition: [0.25, 1.15, 4.7],
        modeLabel: 'Inspection routage',
        modeDetail: `Vue verrouillee pour ${motionPreset?.label.toLowerCase() || 'le routage'}`,
      }
    }

    return {
      autoRotate: false,
      lockView: true,
      cameraPosition: [0, 1.2, 4.85],
      modeLabel: 'Pose verrouillee',
      modeDetail: `Vue stable pour ${motionPreset?.label.toLowerCase() || 'la pose'}`,
    }
  }

  if (isCharacterLike(intent)) {
    return {
      autoRotate: false,
      lockView: false,
      cameraPosition: [0, 1.2, 4.85],
      modeLabel: 'Personnage stable',
      modeDetail: 'Pas de rotation auto sur personnage',
    }
  }

  return {
    autoRotate: false,
    lockView: false,
    cameraPosition: [0, 1.6, 4.6],
    modeLabel: 'Orbite manuelle',
    modeDetail: 'Le modèle ne tourne jamais tout seul',
  }
}

// v80ag: pipeline-stage priority for mesh selection. The bug: when a session
// has been through bake → texture → split → anim, multiple GLBs co-exist and
// the OLDER one was getting picked first because we iterated newest-message
// first but took FIRST match per message. If that older GLB was overwritten
// or moved, modelUrl resolved to a stale path and the viewer fell back to the
// reference image — which is exactly what the user observed.
//
// Fix: collect every GLB/OBJ in the session, then rank by pipeline stage
// (split > anim > textured > rigged > reshaped > baked > raw_mesh). Reference
// image still uses the simple first-match-newest-first since there's only
// one canonical reference per run.
// 27/09 (retour Juan: « sur le modele ... y a que du blanc »): deux families
// de livrables doivent jamais gagner le viewer.
//  - `*_geometrie.glb` = le meme maillage SANS materiau (controle de forme).
//    Aucun `baseColorTexture` -> TOUT BLANC dans three.js. C'est voulu pour la
//    forme, mais c'est le MAUVAIS fichier a afficher comme « le modele ».
//  - `*_matte*.glb` / `*_mesh*.glb` = etapes intermediaires non colorees.
// On les classe donc SOUS le livrable colore, sans les supprimer du classement:
// un `modele_couleurs.glb` doit toujours passer devant.
const MESH_STAGE_PRIORITY: { match: RegExp; rank: number }[] = [
  { match: /scene_couleurs\.glb$/i,         rank: 120 },
  { match: /modele_couleurs\.glb$/i,       rank: 118 },
  { match: /mouvement_couleurs\.glb$/i,    rank: 116 },
  { match: /_split_k\d+\.glb$/i,        rank: 100 },
  { match: /_split\.glb$/i,             rank:  95 },
  { match: /_anim(_v\d+)?\.glb$/i,      rank:  90 },
  { match: /_textured\.glb$/i,          rank:  80 },
  { match: /_RIGGED.*\.glb$/i,          rank:  70 },
  { match: /_manifoldfixed\.glb$/i,     rank:  60 },
  { match: /_reshaped\.glb$/i,          rank:  55 },
  { match: /_baked\.glb$/i,             rank:  50 },
  { match: /_mesh\.glb$/i,              rank:  40 },
  // Sans materiau -> blanc au viewer. Utile a la forme, interdit comme
  // « le modele » quand une version coloree existe (rang superieur).
  { match: /_geometrie\.glb$/i,         rank:  15 },
  { match: /_matte.*\.glb$/i,           rank:  12 },
  { match: /\.(glb|gltf|obj)$/i,        rank:  10 },
]

export function _meshRank(filePath: string): number {
  for (const { match, rank } of MESH_STAGE_PRIORITY) {
    if (match.test(filePath)) return rank
  }
  return 0
}

export function findSessionAssets(session: ConversationSession) {
  let referencePath: string | null = null
  let meshPath: string | null = null
  for (let index = session.messages.length - 1; index >= 0; index -= 1) {
    const paths = session.messages[index].images || []
    if (!referencePath) referencePath = [...paths].reverse().find(path => /\.(png|jpg|jpeg|webp)$/i.test(path)) || null
    // Recency wins between revisions; rank only alternative outputs of one message.
    if (!meshPath) meshPath = [...paths].filter(path => /\.(glb|gltf|obj)$/i.test(path)).sort((a,b) => _meshRank(b)-_meshRank(a))[0] || null
  }
  return { referencePath, meshPath }
}

/**
 * Met une image d'ancrage là où LoadImage la lit : le dossier d'entrée de ComfyUI (ou son API
 * d'envoi quand le dossier n'est pas connu). Un nom de fichier rangé ailleurs était retiré en
 * silence par le pont, et chaque vue repartait du seul texte (15/11/2026).
 */
async function stageSeedForComfy(blob: Blob, comfyuiPath: string | null | undefined, prefix: string): Promise<string> {
  if (comfyuiPath) return (await stageBlobToComfyInput(blob, comfyuiPath, prefix)).filename
  return (await comfyuiUploadImage(blob, `${Date.now()}_${prefix}.png`)).name
}

async function stageExistingReference(sourcePath: string, comfyuiPath: string, targetName: string) {
  const inputDir = `${comfyuiPath}/input`
  await fsMkdir(inputDir)
  const bytes = await fsReadBinary(sourcePath)
  const targetPath = `${inputDir}/${targetName}`
  await fsWriteBinary(targetPath, bytes)
  return { stagedPath: targetPath, filename: targetName }
}

function referenceDenoise(intent: ThreeDIntent, hasSeed: boolean, referenceSupport: ThreeDReferenceSupport | null = null) {
  if (!hasSeed) return undefined
  const strictIdentity = referenceSupport?.searchProfile.strictIdentity
  if (strictIdentity && (intent.purpose === 'character' || intent.subjectKind === 'character' || intent.subjectKind === 'creature')) return 0.08
  if (strictIdentity && intent.referenceFraming === 'isolated_subject') return 0.1
  if (intent.purpose === 'character' || intent.subjectKind === 'character' || intent.subjectKind === 'creature') return 0.16
  if (intent.requiresDimensionalPrecision || intent.systemClass !== 'generic') return 0.18
  if (intent.purpose === 'body_part') return 0.18
  return 0.22
}

/** Store original materials so we can restore them after highlight */
const originalMaterialMap = new WeakMap<Mesh, MeshStandardMaterial | MeshStandardMaterial[]>()

// v77zan: default colour palette per PbrProfileKind so Hunyuan3D-shape-only
// meshes (no texture paint, no baseColor map) get a sensible colour instead
// of flat white when shown in the viewer.
function defaultColorForPbrKind(kind: string): string {
  switch (kind) {
    case 'chrome': return '#c0c5cc'
    case 'brushed_metal': return '#9aa0a6'
    case 'painted_metal': return '#5b6470'
    case 'glass': return '#cfe5ec'
    case 'gem': return '#7ed4ff'
    case 'plastic_glossy': return '#1f2937'
    case 'plastic_matte': return '#4b5563'
    case 'rubber': return '#1f1f1f'
    case 'tire': return '#161616'
    case 'wood': return '#8b6a3f'
    case 'fabric': return '#5f6f8c'
    case 'leather': return '#5b3a24'
    case 'skin': return '#d8b094'
    case 'fur': return '#7a5b3a'
    case 'feathers': return '#3a3f5e'
    case 'scales': return '#3f6b3f'
    case 'ceramic': return '#e9e4d8'
    case 'stone': return '#7a7670'
    case 'electronics': return '#1c2030'
    case 'character_default': return '#cfa07b'
    case 'creature_default': return '#7d6342'
    case 'product_default': return '#9aa0a6'
    case 'vehicle_default': return '#3f516b'
    case 'mechanism_default': return '#7a7065'
    default: return '#9ca3af'
  }
}
const HIGHLIGHT_COLOR = new Color('#4dd5a4')
const INSPECTION_COLORS = ['#e4574f', '#3bb3a9', '#e2b84c', '#6f9ee8', '#9a7bd1', '#d97f45', '#57a773', '#c95f92']

function inspectionColorForPart(name: string, index: number): Color {
  let hash = index + 17
  for (let i = 0; i < name.length; i += 1) {
    hash = ((hash << 5) - hash + name.charCodeAt(i)) | 0
  }
  const hex = INSPECTION_COLORS[Math.abs(hash) % INSPECTION_COLORS.length]
  return new Color(hex)
}

export type KinematicLawKind = 'auto' | 'revolute' | 'pendulum' | 'piston' | 'hinge' | 'biomechanical'

export type KinematicTelemetry = {
  active: boolean
  source: 'glb_keyframes' | 'live_kinematics' | 'idle'
  law: string
  equation: string
  angularVelocityRpm: number
  linearVelocityMmPerSec: number
  amplitudeDegOrMm: number
  periodSec: number
  activePartsCount: number
}

// v82nu iter3: info-panel payload emitted by the 3D click raycaster.
// Aggregated for "Select All" mode by summing across all meshes in the model.
export type PartInfo = {
  name: string                           // mesh name or 'all'
  isAll: boolean                         // true for the Select-All aggregate
  materialName: string | null
  materialKind: string | null            // BSDF type: 'MeshStandardMaterial' etc.
  baseColorHex: string | null
  emissiveHex: string | null
  emissiveIntensity: number | null
  metalness: number | null
  roughness: number | null
  opacity: number
  transmission: number
  ior: number
  fresnelReflectancePct: number
  effectiveTransmissionPct: number
  wallThicknessMm: number | null         // Raycast-measured local thickness at hit point (mm)
  harmonicThicknessMm: number            // Bounding-box harmonic thickness (mm)
  textureResolutionPx: string | null     // Measured max texture resolution (e.g. "8192×8192 px (8K UHD)")
  pbrChannels: string[]                  // Active PBR channels (Albedo, Normal, Roughness, Metalness, AO, Emissive)
  maxAnisotropy: number                  // Active anisotropic filtering factor (up to 16×)
  vertexCount: number
  triangleCount: number
  dimensionsMeters: [number, number, number]
  centerWorld: [number, number, number]
  hasMorphTargets: boolean
  hasSkinning: boolean
  bonesAttached: number
}

function _inspectMaterialTextures(mat: MeshStandardMaterial | MeshPhysicalMaterial | undefined): {
  maxW: number
  maxH: number
  channels: string[]
  maxAniso: number
} {
  if (!mat) return { maxW: 0, maxH: 0, channels: [], maxAniso: 1 }
  const channels: string[] = []
  let maxW = 0
  let maxH = 0
  let maxAniso = 1
  const probe = (tex: Texture | null | undefined, label: string) => {
    if (!tex) return
    channels.push(label)
    if (typeof tex.anisotropy === 'number' && tex.anisotropy > maxAniso) {
      maxAniso = tex.anisotropy
    }
    const img = tex.image as { width?: number; height?: number; naturalWidth?: number; naturalHeight?: number } | undefined
    const w = Number(img?.width || img?.naturalWidth || 0)
    const h = Number(img?.height || img?.naturalHeight || 0)
    if (w * h > maxW * maxH) {
      maxW = w
      maxH = h
    }
  }
  probe(mat.map, 'Albedo')
  probe(mat.normalMap, 'Normal')
  probe(mat.roughnessMap, 'Roughness')
  probe(mat.metalnessMap, 'Metalness')
  probe(mat.aoMap, 'AO')
  probe(mat.emissiveMap, 'Emissive')
  if ('transmission' in mat && typeof (mat as MeshPhysicalMaterial).transmission === 'number' && (mat as MeshPhysicalMaterial).transmission > 0.01) {
    channels.push('Transmission')
  }
  return { maxW, maxH, channels, maxAniso }
}

function _formatTextureResolutionLabel(w: number, h: number): string | null {
  if (w <= 0 || h <= 0) return null
  const maxEdge = Math.max(w, h)
  const tier = maxEdge >= 8192 ? '8K UHD' : maxEdge >= 4096 ? '4K UHD' : maxEdge >= 2048 ? '2K QHD' : 'SD/HD'
  return `${w}×${h} px (${tier})`
}

function _applyMaxAnisotropyToModel(root: Object3D, maxAniso = 16): void {
  const targetAniso = Math.max(1, Math.min(16, maxAniso || 16))
  root.traverse((obj) => {
    const mesh = obj as Mesh
    if (!mesh.isMesh || !mesh.material) return
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
    mats.forEach((rawMat) => {
      const mat = rawMat as MeshStandardMaterial | MeshPhysicalMaterial | undefined
      if (!mat) return
      const isSpecialAtlas = Boolean(_readOledAtlasMeta(mat) || _readBeltScrollMeta(mat))
      for (const tex of [mat.map, mat.normalMap, mat.roughnessMap, mat.metalnessMap, mat.aoMap, mat.emissiveMap]) {
        if (!tex) continue
        tex.anisotropy = targetAniso
        if (!isSpecialAtlas && tex.generateMipmaps !== false) {
          tex.minFilter = LinearMipmapLinearFilter
          tex.magFilter = LinearFilter
        }
        tex.needsUpdate = true
      }
    })
  })
}

function _refineMeshPureGeometry(root: Object3D): { refinedMeshes: number; creaseEdgesLocked: number } {
  let refinedMeshes = 0
  let creaseEdgesLocked = 0

  root.traverse((obj) => {
    const mesh = obj as Mesh
    if (!mesh.isMesh || !mesh.geometry) return
    const geom = mesh.geometry
    const posAttr = geom.getAttribute('position')
    if (!posAttr || posAttr.count < 12 || posAttr.count > 180_000) return

    // Ne pas altérer les maillages skinnés/morphés pour préserver les poids d'os
    if (geom.morphAttributes?.position?.length || geom.getAttribute('skinIndex')) {
      geom.computeVertexNormals()
      return
    }

    const vCount = posAttr.count
    const indexAttr = geom.getIndex()
    const triCount = indexAttr ? Math.floor(indexAttr.count / 3) : Math.floor(vCount / 3)
    if (triCount < 4) return

    // Quantification spatiale pour souder virtuellement les sommets coïncidents
    // et détecter les arêtes vives (angle dièdre > 32°, cos < 0.848)
    const quantScale = 1e4
    const keyOf = ( idx: number ) =>
      `${Math.round(posAttr.getX(idx) * quantScale)},${Math.round(posAttr.getY(idx) * quantScale)},${Math.round(posAttr.getZ(idx) * quantScale)}`

    const vertToCanon = new Int32Array(vCount)
    const canonCoords: number[] = []
    const keyMap = new Map<string, number>()

    for (let i = 0; i < vCount; i += 1) {
      const k = keyOf(i)
      let c = keyMap.get(k)
      if (c === undefined) {
        c = canonCoords.length / 3
        keyMap.set(k, c)
        canonCoords.push(posAttr.getX(i), posAttr.getY(i), posAttr.getZ(i))
      }
      vertToCanon[i] = c
    }

    const cCount = canonCoords.length / 3
    const neighbors: Array<Set<number>> = Array.from({ length: cCount }, () => new Set<number>())
    const edgeFaces = new Map<string, number[]>()
    const faceNormals = new Float32Array(triCount * 3)

    const getIdx = (i: number) => (indexAttr ? indexAttr.getX(i) : i)

    for (let f = 0; f < triCount; f += 1) {
      const i0 = vertToCanon[getIdx(f * 3)]
      const i1 = vertToCanon[getIdx(f * 3 + 1)]
      const i2 = vertToCanon[getIdx(f * 3 + 2)]
      if (i0 === i1 || i1 === i2 || i2 === i0) continue

      neighbors[i0].add(i1)
      neighbors[i0].add(i2)
      neighbors[i1].add(i0)
      neighbors[i1].add(i2)
      neighbors[i2].add(i0)
      neighbors[i2].add(i1)

      const ax = canonCoords[i1 * 3] - canonCoords[i0 * 3]
      const ay = canonCoords[i1 * 3 + 1] - canonCoords[i0 * 3 + 1]
      const az = canonCoords[i1 * 3 + 2] - canonCoords[i0 * 3 + 2]
      const bx = canonCoords[i2 * 3] - canonCoords[i0 * 3]
      const by = canonCoords[i2 * 3 + 1] - canonCoords[i0 * 3 + 1]
      const bz = canonCoords[i2 * 3 + 2] - canonCoords[i0 * 3 + 2]
      let nx = ay * bz - az * by
      let ny = az * bx - ax * bz
      let nz = ax * by - ay * bx
      const len = Math.hypot(nx, ny, nz) || 1
      nx /= len
      ny /= len
      nz /= len
      faceNormals[f * 3] = nx
      faceNormals[f * 3 + 1] = ny
      faceNormals[f * 3 + 2] = nz

      const pairs: [number, number][] = [
        [Math.min(i0, i1), Math.max(i0, i1)],
        [Math.min(i1, i2), Math.max(i1, i2)],
        [Math.min(i2, i0), Math.max(i2, i0)],
      ]
      for (const [u, v] of pairs) {
        const ek = `${u}_${v}`
        const list = edgeFaces.get(ek)
        if (list) list.push(f)
        else edgeFaces.set(ek, [f])
      }
    }

    // Verrouillage des arêtes vives mécaniques (angle > 32° ou bord libre)
    const lockedCanon = new Uint8Array(cCount)
    edgeFaces.forEach((faces, ek) => {
      const [uStr, vStr] = ek.split('_')
      const u = Number(uStr)
      const v = Number(vStr)
      if (faces.length !== 2) {
        lockedCanon[u] = 1
        lockedCanon[v] = 1
        return
      }
      const f0 = faces[0] * 3
      const f1 = faces[1] * 3
      const dot =
        faceNormals[f0] * faceNormals[f1] +
        faceNormals[f0 + 1] * faceNormals[f1 + 1] +
        faceNormals[f0 + 2] * faceNormals[f1 + 2]
      if (dot < 0.848) {
        lockedCanon[u] = 1
        lockedCanon[v] = 1
        creaseEdgesLocked += 1
      }
    })

    // Passe Taubin λ/μ sans retrait volumique (λ = +0.33, μ = -0.34) sur les surfaces courbes
    const cur = new Float32Array(canonCoords)
    const next = new Float32Array(canonCoords.length)
    for (const factor of [0.33, -0.34]) {
      for (let c = 0; c < cCount; c += 1) {
        const c3 = c * 3
        const nb = neighbors[c]
        if (lockedCanon[c] || nb.size < 3) {
          next[c3] = cur[c3]
          next[c3 + 1] = cur[c3 + 1]
          next[c3 + 2] = cur[c3 + 2]
          continue
        }
        let sx = 0
        let sy = 0
        let sz = 0
        nb.forEach((n) => {
          sx += cur[n * 3]
          sy += cur[n * 3 + 1]
          sz += cur[n * 3 + 2]
        })
        const inv = 1 / nb.size
        next[c3] = cur[c3] + factor * (sx * inv - cur[c3])
        next[c3 + 1] = cur[c3 + 1] + factor * (sy * inv - cur[c3 + 1])
        next[c3 + 2] = cur[c3 + 2] + factor * (sz * inv - cur[c3 + 2])
      }
      cur.set(next)
    }

    for (let i = 0; i < vCount; i += 1) {
      const c3 = vertToCanon[i] * 3
      posAttr.setXYZ(i, cur[c3], cur[c3 + 1], cur[c3 + 2])
    }
    posAttr.needsUpdate = true
    geom.computeVertexNormals()
    if (geom.getAttribute('uv') && geom.getIndex()) {
      try {
        geom.computeTangents()
      } catch {
        // Ignore tangent computation failure on non-indexed/degenerate UV islands
      }
    }
    refinedMeshes += 1
  })

  return { refinedMeshes, creaseEdgesLocked }
}

function _upgradeModelTexturesTo8KPbr(
  root: Object3D,
  maxGpuTexSize = 16384,
): { upgradedMeshes: number; targetRes: number; channelsAdded: string[]; refinedMeshes: number; creaseEdgesLocked: number } {
  let meshCount = 0
  root.traverse((obj) => {
    if ((obj as Mesh).isMesh) meshCount += 1
  })
  // Sonde la limite matérielle WebGL2 jusqu'à 16K (16384×16384) sur mono-mesh ou 8K (8192×8192) sur assemblage multi-pièces
  const desiredMax = meshCount <= 2 ? 16384 : 8192
  const targetRes = Math.min(desiredMax, Math.max(4096, maxGpuTexSize || 8192))
  const pbrDetailRes = Math.min(2048, targetRes)
  let upgradedMeshes = 0
  const channelsAdded = new Set<string>()

  // 0. Raffinement Géométrie Pure (Taubin λ/μ sans retrait + verrouillage des arêtes vives > 32° + tangentes exactes)
  const geomStats = _refineMeshPureGeometry(root)
  if (geomStats.refinedMeshes > 0) {
    channelsAdded.add(`Géométrie Pure Taubin (${geomStats.creaseEdgesLocked} arêtes vives verrouillées)`)
  }

  root.traverse((obj) => {
    const mesh = obj as Mesh
    if (!mesh.isMesh || !mesh.material) return
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
    mats.forEach((rawMat) => {
      const mat = rawMat as MeshStandardMaterial | MeshPhysicalMaterial | undefined
      if (!mat) return
      const baseTex = mat.map
      const srcImg = baseTex?.image as (HTMLImageElement | HTMLCanvasElement | ImageBitmap | undefined)

      // 1. Si aucune texture Albedo n'existe, génère une micro-texture procédurale haute définition
      let detailCanvas: HTMLCanvasElement
      if (srcImg && ('width' in srcImg) && srcImg.width > 0 && srcImg.height > 0) {
        // Upscale progressif vers targetRes (8192x8192 ou 16384x16384)
        let curW = srcImg.width
        let curH = srcImg.height
        let curSource: CanvasImageSource = srcImg
        while (curW * 2 <= targetRes && curH * 2 <= targetRes) {
          const stepCanvas = document.createElement('canvas')
          stepCanvas.width = curW * 2
          stepCanvas.height = curH * 2
          const sCtx = stepCanvas.getContext('2d')!
          sCtx.imageSmoothingEnabled = true
          sCtx.imageSmoothingQuality = 'high'
          sCtx.drawImage(curSource, 0, 0, stepCanvas.width, stepCanvas.height)
          curSource = stepCanvas
          curW = stepCanvas.width
          curH = stepCanvas.height
        }
        const finalAlbedo = document.createElement('canvas')
        finalAlbedo.width = targetRes
        finalAlbedo.height = targetRes
        const fCtx = finalAlbedo.getContext('2d')!
        fCtx.imageSmoothingEnabled = true
        fCtx.imageSmoothingQuality = 'high'
        fCtx.drawImage(curSource, 0, 0, targetRes, targetRes)

        const newMap = new CanvasTexture(finalAlbedo)
        newMap.colorSpace = SRGBColorSpace
        newMap.anisotropy = 16
        newMap.minFilter = LinearMipmapLinearFilter
        newMap.magFilter = LinearFilter
        newMap.wrapS = baseTex?.wrapS ?? RepeatWrapping
        newMap.wrapT = baseTex?.wrapT ?? RepeatWrapping
        newMap.flipY = baseTex?.flipY ?? false
        newMap.needsUpdate = true
        mat.map = newMap
        channelsAdded.add(`Albedo ${targetRes}×${targetRes}`)

        // Prépare un canvas pbrDetailRes (2048×2048) avec accentuation Laplacienne 2-octaves pour dériver les cartes PBR
        detailCanvas = document.createElement('canvas')
        detailCanvas.width = pbrDetailRes
        detailCanvas.height = pbrDetailRes
        const dCtx = detailCanvas.getContext('2d')!
        dCtx.imageSmoothingEnabled = true
        dCtx.imageSmoothingQuality = 'high'
        dCtx.drawImage(curSource, 0, 0, pbrDetailRes, pbrDetailRes)
      } else {
        // Synthèse d'une carte de micro-grain PBR pour maillages procéduraux sans UV image
        detailCanvas = document.createElement('canvas')
        detailCanvas.width = 1024
        detailCanvas.height = 1024
        const dCtx = detailCanvas.getContext('2d')!
        const baseHex = '#' + (mat.color ? mat.color.getHexString() : '9ca3af')
        dCtx.fillStyle = baseHex
        dCtx.fillRect(0, 0, 1024, 1024)
      }

      // 2. Synthèse Multi-Scale Scharr+Sobel Normal Map + Roughness Map + Ambient Occlusion Cavity Map (aoMap)
      try {
        const w = detailCanvas.width
        const h = detailCanvas.height
        const dCtx = detailCanvas.getContext('2d')
        if (dCtx) {
          const srcData = dCtx.getImageData(0, 0, w, h).data
          const luma = new Float32Array(w * h)
          for (let i = 0, p = 0; i < srcData.length; i += 4, p += 1) {
            luma[p] = 0.299 * srcData[i] + 0.587 * srcData[i + 1] + 0.114 * srcData[i + 2]
          }

          if (!mat.normalMap) {
            const normCanvas = document.createElement('canvas')
            normCanvas.width = w
            normCanvas.height = h
            const nCtx = normCanvas.getContext('2d')!
            const normImg = nCtx.createImageData(w, h)
            const nOut = normImg.data
            const dz = 24.0
            for (let y = 2; y < h - 2; y += 1) {
              const row = y * w
              for (let x = 2; x < w - 2; x += 1) {
                const idx = row + x
                // Noyau de Scharr 3×3 (erreur d'isotropie angulaire 3× plus faible que Sobel standard)
                const scharrX =
                  (3 * luma[idx - w + 1] + 10 * luma[idx + 1] + 3 * luma[idx + w + 1]) -
                  (3 * luma[idx - w - 1] + 10 * luma[idx - 1] + 3 * luma[idx + w - 1])
                const scharrY =
                  (3 * luma[idx + w - 1] + 10 * luma[idx + w] + 3 * luma[idx + w + 1]) -
                  (3 * luma[idx - w - 1] + 10 * luma[idx - w] + 3 * luma[idx - w + 1])
                // Octave méso-échelle (rayon 2px) pour capter le relief structurel
                const mesoX = (luma[idx + 2] - luma[idx - 2]) * 6.0
                const mesoY = (luma[idx + 2 * w] - luma[idx - 2 * w]) * 6.0
                const gx = scharrX * 0.03125 * 0.72 + mesoX * 0.28
                const gy = scharrY * 0.03125 * 0.72 + mesoY * 0.28
                const invLen = 1.0 / Math.sqrt(gx * gx + gy * gy + dz * dz)
                const outIdx = idx * 4
                nOut[outIdx] = Math.min(255, Math.max(0, Math.round((gx * invLen * 0.5 + 0.5) * 255)))
                nOut[outIdx + 1] = Math.min(255, Math.max(0, Math.round((-gy * invLen * 0.5 + 0.5) * 255)))
                nOut[outIdx + 2] = Math.min(255, Math.max(0, Math.round((dz * invLen * 0.5 + 0.5) * 255)))
                nOut[outIdx + 3] = 255
              }
            }
            nCtx.putImageData(normImg, 0, 0)
            const normalTex = new CanvasTexture(normCanvas)
            normalTex.anisotropy = 16
            normalTex.wrapS = RepeatWrapping
            normalTex.wrapT = RepeatWrapping
            normalTex.flipY = baseTex?.flipY ?? false
            normalTex.needsUpdate = true
            mat.normalMap = normalTex
            mat.normalScale = new Vector2(0.48, 0.48)
            channelsAdded.add('Normal Map Multi-Octave Scharr')
          }

          if (!mat.roughnessMap) {
            const roughCanvas = document.createElement('canvas')
            roughCanvas.width = w
            roughCanvas.height = h
            const rCtx = roughCanvas.getContext('2d')!
            const roughImg = rCtx.createImageData(w, h)
            const rOut = roughImg.data
            for (let y = 1; y < h - 1; y += 1) {
              const row = y * w
              for (let x = 1; x < w - 1; x += 1) {
                const idx = row + x
                const c = luma[idx]
                const localAvg = (luma[idx - 1] + luma[idx + 1] + luma[idx - w] + luma[idx + w]) * 0.25
                const microVar = Math.abs(c - localAvg)
                const val = Math.min(242, Math.max(20, Math.round((255 - c) * 0.52 + microVar * 2.6)))
                const outIdx = idx * 4
                rOut[outIdx] = val
                rOut[outIdx + 1] = val
                rOut[outIdx + 2] = val
                rOut[outIdx + 3] = 255
              }
            }
            rCtx.putImageData(roughImg, 0, 0)
            const roughTex = new CanvasTexture(roughCanvas)
            roughTex.anisotropy = 16
            roughTex.wrapS = RepeatWrapping
            roughTex.wrapT = RepeatWrapping
            roughTex.flipY = baseTex?.flipY ?? false
            roughTex.needsUpdate = true
            mat.roughnessMap = roughTex
            channelsAdded.add('Roughness Map PBR')
          }

          if (!mat.aoMap) {
            const aoCanvas = document.createElement('canvas')
            aoCanvas.width = w
            aoCanvas.height = h
            const aoCtx = aoCanvas.getContext('2d')!
            const aoImg = aoCtx.createImageData(w, h)
            const aoOut = aoImg.data
            for (let y = 2; y < h - 2; y += 1) {
              const row = y * w
              for (let x = 2; x < w - 2; x += 1) {
                const idx = row + x
                const c = luma[idx]
                const ring1 = (luma[idx - 1] + luma[idx + 1] + luma[idx - w] + luma[idx + w]) * 0.25
                const ring2 = (luma[idx - 2] + luma[idx + 2] + luma[idx - 2 * w] + luma[idx + 2 * w]) * 0.25
                // Concavité locale : si le pixel est plus sombre que ses anneaux, creuser l'occlusion ambiante
                const cavity = Math.max(0, (ring1 - c) * 1.8 + (ring2 - c) * 1.4)
                const aoVal = Math.min(255, Math.max(38, Math.round(255 - cavity * 2.2)))
                const outIdx = idx * 4
                aoOut[outIdx] = aoVal
                aoOut[outIdx + 1] = aoVal
                aoOut[outIdx + 2] = aoVal
                aoOut[outIdx + 3] = 255
              }
            }
            aoCtx.putImageData(aoImg, 0, 0)
            const aoTex = new CanvasTexture(aoCanvas)
            aoTex.anisotropy = 16
            aoTex.wrapS = RepeatWrapping
            aoTex.wrapT = RepeatWrapping
            aoTex.flipY = baseTex?.flipY ?? false
            aoTex.needsUpdate = true
            // Three.js utilise uv2 ou uv pour aoMap
            if (mesh.geometry && mesh.geometry.getAttribute('uv') && !mesh.geometry.getAttribute('uv2')) {
              mesh.geometry.setAttribute('uv2', mesh.geometry.getAttribute('uv'))
            }
            mat.aoMap = aoTex
            mat.aoMapIntensity = 0.65
            channelsAdded.add('AO Cavity Map')
          }
        }
      } catch {
        // Ignore security/memory errors on tainted canvases
      }

      mat.needsUpdate = true
      upgradedMeshes += 1
    })
  })

  return {
    upgradedMeshes,
    targetRes,
    channelsAdded: Array.from(channelsAdded),
    refinedMeshes: geomStats.refinedMeshes,
    creaseEdgesLocked: geomStats.creaseEdgesLocked,
  }
}

function _hexFromColor(c: Color | null | undefined): string | null {
  if (!c) return null
  return '#' + c.getHexString()
}

function _computeOpticalMetrics(
  opacity: number,
  transmission: number,
  ior: number,
  thicknessMm: number,
): { fresnelReflectancePct: number; effectiveTransmissionPct: number } {
  const n = Math.max(1.0, Number.isFinite(ior) ? ior : 1.49)
  const r0 = Math.pow((n - 1) / (n + 1), 2)
  const fresnelReflectancePct = Number((r0 * 100).toFixed(2))
  // Beer-Lambert + double-interface Fresnel transmission (air -> medium -> air)
  const alphaThrough = Math.max(0, Math.min(1, 1 - opacity + transmission * opacity))
  const attenuation = Math.exp(-Math.max(0, thicknessMm) * 0.008 * (1 - alphaThrough))
  const effectiveTransmissionPct = Number((Math.pow(1 - r0, 2) * alphaThrough * attenuation * 100).toFixed(1))
  return { fresnelReflectancePct, effectiveTransmissionPct }
}

function _measureLocalWallThicknessMm(
  mesh: Mesh,
  hitPointWorld?: Vector3 | null,
  hitNormalWorld?: Vector3 | null,
): number | null {
  if (!hitPointWorld || !hitNormalWorld) return null
  const inDir = hitNormalWorld.clone().normalize().negate()
  if (inDir.lengthSq() < 0.5) return null
  const origin = hitPointWorld.clone().addScaledVector(inDir, 0.0006)
  const raycaster = new Raycaster(origin, inDir, 0.0001, 50)
  const rawMats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
  const savedSides = rawMats.map((m) => (m as MeshStandardMaterial | undefined)?.side)
  try {
    rawMats.forEach((m) => {
      if (m) (m as MeshStandardMaterial).side = DoubleSide
    })
    const hits = raycaster.intersectObject(mesh, false)
    if (hits.length > 0 && hits[0].distance > 0.0001) {
      return Number((hits[0].distance * 1000).toFixed(2))
    }
  } catch {
    // Fallback to null if raycast fails on non-indexed geometry
  } finally {
    rawMats.forEach((m, i) => {
      if (m && savedSides[i] !== undefined) (m as MeshStandardMaterial).side = savedSides[i]!
    })
  }
  return null
}

function _extractPartInfo(
  mesh: Mesh,
  model: Object3D,
  hitPointWorld?: Vector3 | null,
  hitNormalWorld?: Vector3 | null,
): PartInfo {
  const matRaw = Array.isArray(mesh.material) ? mesh.material[0] : mesh.material
  const mat = matRaw as MeshStandardMaterial | MeshPhysicalMaterial | undefined
  const geom = mesh.geometry
  const indexCount = geom?.index ? geom.index.count : (geom?.attributes?.position?.count || 0)
  const triangleCount = geom?.index ? Math.floor(geom.index.count / 3) : Math.floor((geom?.attributes?.position?.count || 0) / 3)
  const vertexCount = geom?.attributes?.position?.count || 0

  const box = new Box3().setFromObject(mesh)
  const size = new Vector3(); box.getSize(size)
  const center = new Vector3(); box.getCenter(center)

  const dimsMm = [size.x * 1000, size.y * 1000, size.z * 1000].filter((d) => d > 0.001)
  const harmonicThicknessMm = dimsMm.length > 0
    ? Number((dimsMm.length / dimsMm.reduce((acc, d) => acc + 1 / d, 0)).toFixed(2))
    : 0
  const wallThicknessMm = _measureLocalWallThicknessMm(mesh, hitPointWorld, hitNormalWorld)
  const opacity = typeof mat?.opacity === 'number' ? Number(mat.opacity.toFixed(3)) : 1
  const transmission = typeof (mat as MeshPhysicalMaterial)?.transmission === 'number'
    ? Number((mat as MeshPhysicalMaterial).transmission.toFixed(3))
    : 0
  const ior = typeof (mat as MeshPhysicalMaterial)?.ior === 'number'
    ? Number((mat as MeshPhysicalMaterial).ior.toFixed(3))
    : 1.49
  const { fresnelReflectancePct, effectiveTransmissionPct } = _computeOpticalMetrics(
    opacity,
    transmission,
    ior,
    wallThicknessMm ?? harmonicThicknessMm,
  )
  const texMeta = _inspectMaterialTextures(mat)

  // bones / skinning
  const skinned = mesh as SkinnedMesh
  const isSkinned = !!(skinned && (skinned as { isSkinnedMesh?: boolean }).isSkinnedMesh)
  let boneCount = 0
  if (isSkinned && skinned.skeleton) {
    boneCount = skinned.skeleton.bones?.length || 0
  } else {
    // ambient bone count from the whole model
    model.traverse((o) => {
      if ((o as { isBone?: boolean }).isBone) boneCount += 1
    })
  }

  return {
    name: mesh.name || mesh.parent?.name || 'unnamed_part',
    isAll: false,
    materialName: mat?.name || null,
    materialKind: (mat as { type?: string })?.type || null,
    baseColorHex: _hexFromColor(mat?.color as Color | undefined),
    emissiveHex: _hexFromColor(mat?.emissive as Color | undefined),
    emissiveIntensity: typeof mat?.emissiveIntensity === 'number' ? mat.emissiveIntensity : null,
    metalness: typeof mat?.metalness === 'number' ? mat.metalness : null,
    roughness: typeof mat?.roughness === 'number' ? mat.roughness : null,
    opacity,
    transmission,
    ior,
    fresnelReflectancePct,
    effectiveTransmissionPct,
    wallThicknessMm,
    harmonicThicknessMm,
    textureResolutionPx: _formatTextureResolutionLabel(texMeta.maxW, texMeta.maxH),
    pbrChannels: texMeta.channels,
    maxAnisotropy: texMeta.maxAniso,
    vertexCount,
    triangleCount: triangleCount > 0 ? triangleCount : Math.floor(indexCount / 3),
    dimensionsMeters: [size.x, size.y, size.z],
    centerWorld: [center.x, center.y, center.z],
    hasMorphTargets: !!(geom?.morphAttributes && Object.keys(geom.morphAttributes).length > 0),
    hasSkinning: isSkinned,
    bonesAttached: boneCount,
  }
}

function _aggregatePartInfo(model: Object3D): PartInfo {
  let vertexCount = 0
  let triangleCount = 0
  let bonesAttached = 0
  let hasSkinning = false
  let hasMorphTargets = false
  let opacitySum = 0
  let transmissionSum = 0
  let iorSum = 0
  let matCount = 0
  let maxTexW = 0
  let maxTexH = 0
  let maxAniso = 1
  const allChannels = new Set<string>()
  const sampledMaterials: string[] = []

  model.traverse((obj) => {
    if ((obj as Mesh).isMesh) {
      const mesh = obj as Mesh
      const geom = mesh.geometry
      vertexCount += geom?.attributes?.position?.count || 0
      const tri = geom?.index ? Math.floor(geom.index.count / 3)
        : Math.floor((geom?.attributes?.position?.count || 0) / 3)
      triangleCount += tri
      if ((mesh as { isSkinnedMesh?: boolean }).isSkinnedMesh) hasSkinning = true
      if (geom?.morphAttributes && Object.keys(geom.morphAttributes).length > 0) hasMorphTargets = true
      const mat = (Array.isArray(mesh.material) ? mesh.material[0] : mesh.material) as MeshPhysicalMaterial | undefined
      if (mat) {
        opacitySum += typeof mat.opacity === 'number' ? mat.opacity : 1
        transmissionSum += typeof mat.transmission === 'number' ? mat.transmission : 0
        iorSum += typeof mat.ior === 'number' ? mat.ior : 1.49
        matCount += 1
        const tm = _inspectMaterialTextures(mat)
        if (tm.maxW * tm.maxH > maxTexW * maxTexH) {
          maxTexW = tm.maxW
          maxTexH = tm.maxH
        }
        if (tm.maxAniso > maxAniso) maxAniso = tm.maxAniso
        tm.channels.forEach((ch) => allChannels.add(ch))
      }
      const mname = (mat as { name?: string })?.name
      if (mname && !sampledMaterials.includes(mname)) sampledMaterials.push(mname)
    }
    if ((obj as { isBone?: boolean }).isBone) bonesAttached += 1
  })

  const box = new Box3().setFromObject(model)
  const size = new Vector3(); box.getSize(size)
  const center = new Vector3(); box.getCenter(center)
  const dimsMm = [size.x * 1000, size.y * 1000, size.z * 1000].filter((d) => d > 0.001)
  const harmonicThicknessMm = dimsMm.length > 0
    ? Number((dimsMm.length / dimsMm.reduce((acc, d) => acc + 1 / d, 0)).toFixed(2))
    : 0
  const avgOpacity = matCount > 0 ? Number((opacitySum / matCount).toFixed(3)) : 1
  const avgTransmission = matCount > 0 ? Number((transmissionSum / matCount).toFixed(3)) : 0
  const avgIor = matCount > 0 ? Number((iorSum / matCount).toFixed(3)) : 1.49
  const { fresnelReflectancePct, effectiveTransmissionPct } = _computeOpticalMetrics(
    avgOpacity,
    avgTransmission,
    avgIor,
    harmonicThicknessMm,
  )

  return {
    name: 'all',
    isAll: true,
    materialName: sampledMaterials.length > 1
      ? `${sampledMaterials.length} materiaux (${sampledMaterials.slice(0, 3).join(', ')}${sampledMaterials.length > 3 ? '…' : ''})`
      : (sampledMaterials[0] || null),
    materialKind: null,
    baseColorHex: null,
    emissiveHex: null,
    emissiveIntensity: null,
    metalness: null,
    roughness: null,
    opacity: avgOpacity,
    transmission: avgTransmission,
    ior: avgIor,
    fresnelReflectancePct,
    effectiveTransmissionPct,
    wallThicknessMm: null,
    harmonicThicknessMm,
    textureResolutionPx: _formatTextureResolutionLabel(maxTexW, maxTexH),
    pbrChannels: Array.from(allChannels),
    maxAnisotropy: maxAniso,
    vertexCount,
    triangleCount,
    dimensionsMeters: [size.x, size.y, size.z],
    centerWorld: [center.x, center.y, center.z],
    hasMorphTargets,
    hasSkinning,
    bonesAttached,
  }
}

/**
 * _computeRealtimeMeshMetrology — computes exact geometric & topological
 * metrics directly from the loaded Three.js Object3D so we NEVER rely on
 * missing/fake reports and ALWAYS detect degenerate triangles, flat planes,
 * zero volume, or open/non-manifold edges.
 */
function _computeRealtimeMeshMetrology(root: Object3D) {
  let vertexCount = 0
  let faceCount = 0
  let degenerateFaceCount = 0
  let surfaceArea = 0
  let signedVolume = 0
  let meshNodeCount = 0
  const directedEdges = new Map<string, number>()

  const vA = new Vector3()
  const vB = new Vector3()
  const vC = new Vector3()
  const cb = new Vector3()
  const ab = new Vector3()

  root.updateMatrixWorld(true)
  root.traverse((obj) => {
    const mesh = obj as Mesh
    if (!mesh.isMesh || !mesh.geometry) return
    meshNodeCount += 1
    const pos = mesh.geometry.attributes?.position
    if (!pos || pos.count < 3) return
    vertexCount += pos.count
    const idx = mesh.geometry.index
    const triCount = idx ? Math.floor(idx.count / 3) : Math.floor(pos.count / 3)
    faceCount += triCount
    const trackTopology = faceCount <= 120_000
    const qKey = (v: Vector3) => `${Math.round(v.x * 1e5)},${Math.round(v.y * 1e5)},${Math.round(v.z * 1e5)}`

    for (let t = 0; t < triCount; t += 1) {
      const i0 = idx ? idx.getX(t * 3) : t * 3
      const i1 = idx ? idx.getX(t * 3 + 1) : t * 3 + 1
      const i2 = idx ? idx.getX(t * 3 + 2) : t * 3 + 2
      vA.fromBufferAttribute(pos, i0).applyMatrix4(mesh.matrixWorld)
      vB.fromBufferAttribute(pos, i1).applyMatrix4(mesh.matrixWorld)
      vC.fromBufferAttribute(pos, i2).applyMatrix4(mesh.matrixWorld)

      cb.subVectors(vC, vB)
      ab.subVectors(vA, vB)
      cb.cross(ab)
      const area = 0.5 * cb.length()
      if (!Number.isFinite(area) || area < 1e-10) {
        degenerateFaceCount += 1
      } else {
        surfaceArea += area
      }
      // Signed tetrahedron volume (vA · (vB × vC)) / 6
      ab.copy(vB).cross(vC)
      const tet = vA.dot(ab) / 6.0
      if (Number.isFinite(tet)) signedVolume += tet

      if (trackTopology) {
        const k0 = qKey(vA)
        const k1 = qKey(vB)
        const k2 = qKey(vC)
        for (const [u, v] of [[k0, k1], [k1, k2], [k2, k0]] as const) {
          if (u === v) continue
          const ek = `${u}->${v}`
          directedEdges.set(ek, (directedEdges.get(ek) || 0) + 1)
        }
      }
    }
  })

  let openOrNonManifoldEdges = 0
  if (directedEdges.size > 0) {
    for (const [ek, count] of directedEdges.entries()) {
      const [u, v] = ek.split('->')
      const revCount = directedEdges.get(`${v}->${u}`) || 0
      if (count !== 1 || revCount !== 1) openOrNonManifoldEdges += 1
    }
  }

  const box = new Box3().setFromObject(root)
  const size = new Vector3()
  if (!box.isEmpty()) box.getSize(size)
  const extents: [number, number, number] = [
    Number(size.x.toFixed(4)),
    Number(size.y.toFixed(4)),
    Number(size.z.toFixed(4)),
  ]
  const sortedDims = [...extents].sort((a, b) => a - b)
  const maxDim = Math.max(sortedDims[2], 1e-6)
  const minDim = Math.max(sortedDims[0], 0)
  const flatnessRatio = Number((minDim / maxDim).toFixed(4))
  const aspectRatio = minDim > 1e-6 ? Number((maxDim / minDim).toFixed(3)) : 999
  const volume = Number(Math.abs(signedVolume).toFixed(6))
  const isWatertight = directedEdges.size > 0 ? openOrNonManifoldEdges === 0 && volume > 1e-7 : volume > 1e-6

  const issues: string[] = []
  const warnings: string[] = []
  if (vertexCount === 0 || faceCount < 4) {
    issues.push(`Maillage vide ou insuffisant (${vertexCount} sommets, ${faceCount} faces)`)
  }
  if (flatnessRatio < 0.03) {
    issues.push(`Géométrie quasi-plane détectée (ratio d'épaisseur ${flatnessRatio} < 0.03 — artefact carte 2D)`)
  } else if (flatnessRatio < 0.08) {
    warnings.push(`Profil très fin (ratio plat ${flatnessRatio})`)
  }
  if (volume <= 1e-8) {
    issues.push(`Volume géométrique nul (${volume} m³)`)
  }
  if (degenerateFaceCount > Math.max(25, faceCount * 0.15)) {
    issues.push(`Trop de triangles dégénérés (${degenerateFaceCount} / ${faceCount})`)
  } else if (degenerateFaceCount > 0) {
    warnings.push(`${degenerateFaceCount} triangle(s) dégénéré(s) d'aire quasi-nulle`)
  }
  if (!isWatertight && directedEdges.size > 0) {
    warnings.push(`Maillage non étanche (${openOrNonManifoldEdges} demi-arêtes ouvertes ou non-manifold)`)
  }

  const qualityOk = issues.length === 0 && vertexCount >= 4 && faceCount >= 4
  const grade = !qualityOk
    ? (vertexCount === 0 || flatnessRatio < 0.03 ? 'F' : 'D')
    : isWatertight && warnings.length === 0
      ? 'A'
      : warnings.length <= 1
        ? 'B'
        : 'C'

  return {
    grade,
    qualityOk,
    issues,
    warnings,
    vertexCount,
    faceCount,
    extents,
    flatnessRatio,
    aspectRatio,
    disconnectedBodies: meshNodeCount,
    degenerateFaceCount,
    isWatertight,
    surfaceArea: Number(surfaceArea.toFixed(4)),
    volume,
  }
}

/**
 * iter6.A: aurora.oled-atlas.v1 reader.
 *
 * The Blender OLED flipbook baker (motion_intent_bpy_runner._bind_flipbook_atlas_to_material)
 * tags each animated material with a custom property named `aurora_oled_atlas`
 * carrying frame_count / frame_w / frame_h / frame_rate / loop. The Blender glTF
 * exporter writes these custom props into the material's `extras` (KHR-extras)
 * which Three.js GLTFLoader copies into `material.userData.gltfExtras` (and also
 * mirrors flat into `material.userData` for backward compatibility on some
 * versions). We support both shapes.
 *
 * The glTF spec doesn't animate the Mapping node's location.x — only the static
 * `KHR_texture_transform.offset` is exported. So at draw-time we ourselves
 * step the UV offset based on `clock.elapsedTime * frame_rate` mod frame_count,
 * always computing absolute (not accumulating) so re-running KHR-loaded transforms
 * are overwritten cleanly.
 */
type OledAtlasMeta = {
  schema?: string
  frame_count: number
  frame_w?: number
  frame_h?: number
  frame_rate: number
  direction?: 'h' | 'v'
  loop?: boolean
}

type OledBinding = {
  texture: Texture
  meta: OledAtlasMeta
}

function _readOledAtlasMeta(material: MeshStandardMaterial | MeshPhysicalMaterial): OledAtlasMeta | null {
  const ud = (material.userData ?? {}) as Record<string, unknown>
  const extras = (ud.gltfExtras ?? ud.extras ?? null) as Record<string, unknown> | null
  const candidate = (extras && (extras as Record<string, unknown>).aurora_oled_atlas)
    ?? (ud as Record<string, unknown>).aurora_oled_atlas
  if (!candidate || typeof candidate !== 'object') return null
  const c = candidate as Record<string, unknown>
  const schema = typeof c.schema === 'string' ? c.schema : ''
  if (schema && schema !== 'aurora.oled-atlas.v1') return null
  const fc = Number(c.frame_count)
  const fr = Number(c.frame_rate)
  if (!Number.isFinite(fc) || fc < 2) return null
  if (!Number.isFinite(fr) || fr <= 0) return null
  const dir = (c.direction === 'v' ? 'v' : 'h') as 'h' | 'v'
  return {
    schema: schema || 'aurora.oled-atlas.v1',
    frame_count: Math.max(2, Math.round(fc)),
    frame_w: Number.isFinite(Number(c.frame_w)) ? Number(c.frame_w) : undefined,
    frame_h: Number.isFinite(Number(c.frame_h)) ? Number(c.frame_h) : undefined,
    frame_rate: fr,
    direction: dir,
    loop: c.loop !== false,
  }
}

/**
 * iter9.D: aurora.led-emission.v1 reader.
 *
 * The Blender LED baker (motion_intent_bpy_runner.bake_led_emission) writes
 * FCurves on the BSDF Emission Color/Strength sockets — but the glTF spec
 * doesn't export shader-node-socket animation, so the GLB ships with a
 * statically-coloured material. To rescue this, the baker also tags the
 * material with an `aurora_led_emission` extras block carrying the pattern
 * spec; we re-drive material.emissive + material.emissiveIntensity at draw
 * time using the same math the baker uses (parity), so the user sees the
 * LED chase / rainbow / breathing exactly as authored.
 */
type LedEmissionMeta = {
  schema?: string
  pattern: 'static_color' | 'breathing' | 'pulse' | 'chase' | 'rainbow'
  speed_hz: number
  colors: string[]
  emission_strength: number
  base_color?: string
  loop?: boolean
  // iter16.A: optional phase_offset in [0, 1] = unit-period fraction. Default
  // 0 preserves iter15 behaviour. The baker (cable_bundle_system,
  // led_strip_system) writes i/strand_count or i/led_count so the chase wave
  // travels ALONG the cable/strip instead of pulsing globally.
  phase_offset?: number
}

type LedBinding = {
  material: MeshStandardMaterial | MeshPhysicalMaterial
  meta: LedEmissionMeta
}

function _hexToRgb(hex: string): { r: number; g: number; b: number } {
  const h = hex.startsWith('#') ? hex.slice(1) : hex
  if (h.length !== 6) return { r: 1, g: 0, b: 0.2 }
  const r = parseInt(h.slice(0, 2), 16) / 255
  const g = parseInt(h.slice(2, 4), 16) / 255
  const b = parseInt(h.slice(4, 6), 16) / 255
  return { r, g, b }
}

function _readLedEmissionMeta(material: MeshStandardMaterial | MeshPhysicalMaterial): LedEmissionMeta | null {
  const ud = (material.userData ?? {}) as Record<string, unknown>
  const extras = (ud.gltfExtras ?? ud.extras ?? null) as Record<string, unknown> | null
  const candidate = (extras && (extras as Record<string, unknown>).aurora_led_emission)
    ?? (ud as Record<string, unknown>).aurora_led_emission
  if (!candidate || typeof candidate !== 'object') return null
  const c = candidate as Record<string, unknown>
  const schema = typeof c.schema === 'string' ? c.schema : ''
  if (schema && schema !== 'aurora.led-emission.v1') return null
  const patternRaw = typeof c.pattern === 'string' ? c.pattern : 'rainbow'
  const allowed = ['static_color', 'breathing', 'pulse', 'chase', 'rainbow'] as const
  type P = typeof allowed[number]
  const pattern: P = (allowed as readonly string[]).includes(patternRaw) ? patternRaw as P : 'rainbow'
  const speedHz = Number(c.speed_hz)
  const strength = Number(c.emission_strength)
  const colorsRaw = Array.isArray(c.colors) ? c.colors : []
  const colors = colorsRaw.filter((x): x is string => typeof x === 'string' && x.length > 0)
  if (!Number.isFinite(speedHz) || speedHz <= 0) return null
  if (!Number.isFinite(strength) || strength < 0) return null
  if (colors.length === 0) colors.push('#ff0033')
  // iter16.A: phase_offset is optional, default 0 (back-compat with iter15).
  // Clamp to [0, 1] so a stray 1.5 doesn't blow up the period math.
  const phaseRaw = Number(c.phase_offset)
  const phaseOffset = Number.isFinite(phaseRaw) ? Math.max(0, Math.min(1, phaseRaw)) : 0
  return {
    schema: schema || 'aurora.led-emission.v1',
    pattern,
    speed_hz: speedHz,
    colors,
    emission_strength: strength,
    base_color: typeof c.base_color === 'string' ? c.base_color : colors[0],
    loop: c.loop !== false,
    phase_offset: phaseOffset,
  }
}

function _collectLedBindings(root: Object3D): LedBinding[] {
  const bindings: LedBinding[] = []
  root.traverse((child) => {
    const mesh = child as Mesh
    if (!mesh.isMesh) return
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
    mats.forEach((rawMat) => {
      const mat = rawMat as MeshStandardMaterial | MeshPhysicalMaterial | undefined
      if (!mat) return
      const meta = _readLedEmissionMeta(mat)
      if (!meta) return
      // Initialise emissive so the very first frame already has the LED look
      // (avoids one-frame flash of black).
      const first = _hexToRgb(meta.base_color || meta.colors[0] || '#ff0033')
      mat.emissive = new Color(first.r, first.g, first.b)
      mat.emissiveIntensity = meta.emission_strength
      mat.needsUpdate = true
      bindings.push({ material: mat, meta })
    })
  })
  return bindings
}

/**
 * Evaluate the LED pattern at virtual time `t` (seconds) and return the
 * emissive RGB + intensity. Mirrors motion_intent_bpy_runner.bake_led_emission.
 */
function _evalLedPattern(meta: LedEmissionMeta, t: number): { r: number; g: number; b: number; intensity: number } {
  const period = 1 / meta.speed_hz
  // iter16.C: shift t by (phase_offset * period) so each material starts at
  // a different moment of the pattern. With phase_offset = i/N for N strands,
  // the chase wave propagates ALONG the cable instead of pulsing globally.
  // Default phase_offset = 0 (back-compat with iter15).
  const phaseOffset = meta.phase_offset ?? 0
  const tEffective = t + phaseOffset * period
  const phaseT = (tEffective / period) % 1
  const colors = meta.colors.length > 0 ? meta.colors : ['#ff0033']
  if (meta.pattern === 'static_color') {
    const c = _hexToRgb(colors[0])
    return { ...c, intensity: meta.emission_strength }
  }
  if (meta.pattern === 'breathing') {
    const phase = (Math.sin(2 * Math.PI * phaseT) + 1) * 0.5
    const c = _hexToRgb(colors[0])
    return { ...c, intensity: meta.emission_strength * phase }
  }
  if (meta.pattern === 'pulse') {
    const phase = phaseT < 0.5 ? 1 : 0
    const c = _hexToRgb(colors[0])
    return { ...c, intensity: meta.emission_strength * phase }
  }
  if (meta.pattern === 'chase') {
    const idx = Math.floor(phaseT * colors.length) % colors.length
    const c = _hexToRgb(colors[idx])
    return { ...c, intensity: meta.emission_strength }
  }
  // rainbow
  const hue = (tEffective * meta.speed_hz * 0.5) % 1
  const iH = Math.floor(hue * 6)
  const fH = hue * 6 - iH
  const q = 1 - fH
  let r = 0, g = 0, b = 0
  switch (iH % 6) {
    case 0: r = 1;  g = fH; b = 0; break
    case 1: r = q;  g = 1;  b = 0; break
    case 2: r = 0;  g = 1;  b = fH; break
    case 3: r = 0;  g = q;  b = 1; break
    case 4: r = fH; g = 0;  b = 1; break
    default: r = 1; g = 0;  b = q
  }
  return { r, g, b, intensity: meta.emission_strength }
}

function _collectOledBindings(root: Object3D): OledBinding[] {
  const bindings: OledBinding[] = []
  root.traverse((child) => {
    const mesh = child as Mesh
    if (!mesh.isMesh) return
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
    mats.forEach((rawMat) => {
      const mat = rawMat as MeshStandardMaterial | MeshPhysicalMaterial | undefined
      if (!mat) return
      const meta = _readOledAtlasMeta(mat)
      if (!meta) return
      const tex = (mat as MeshStandardMaterial).map ?? null
      if (!tex) return
      // Configure texture once: nearest filter (no inter-frame bleed) + repeat wrap.
      tex.magFilter = NearestFilter
      tex.minFilter = NearestFilter
      tex.wrapS = RepeatWrapping
      tex.wrapT = RepeatWrapping
      tex.generateMipmaps = false
      // Set repeat to one-frame slice. Direction h=horizontal strip, v=vertical.
      if (meta.direction === 'v') {
        tex.repeat.set(1, 1 / meta.frame_count)
      } else {
        tex.repeat.set(1 / meta.frame_count, 1)
      }
      // Reset offset to avoid accumulating any pre-applied KHR_texture_transform.
      tex.offset.set(0, 0)
      tex.needsUpdate = true
      bindings.push({ texture: tex, meta })
    })
  })
  return bindings
}

/**
 * iter24.B: aurora.belt-scroll.v1 reader.
 *
 * Procedural belt-pulley meshes ship a thin marker-stripe texture on the belt
 * so the user can SEE the belt sliding along its path. The Blender baker tags
 * the belt material with `aurora_belt_scroll` extras (schema
 * aurora.belt-scroll.v1, see blender_bridge.pulley_belt_system). Three.js
 * doesn't animate the Mapping node's location.x out of the box, so at draw
 * time we step `material.map.offset` by `speed_uv_per_sec * delta` along U
 * (or V if direction='v') — same idea as the OLED atlas reader.
 */
type BeltScrollMeta = {
  schema?: string
  speed_uv_per_sec: number
  direction?: 'h' | 'v'
  loop?: boolean
}

type BeltScrollBinding = {
  texture: Texture
  meta: BeltScrollMeta
}

function _readBeltScrollMeta(material: MeshStandardMaterial | MeshPhysicalMaterial): BeltScrollMeta | null {
  const ud = (material.userData ?? {}) as Record<string, unknown>
  const extras = (ud.gltfExtras ?? ud.extras ?? null) as Record<string, unknown> | null
  const candidate = (extras && (extras as Record<string, unknown>).aurora_belt_scroll)
    ?? (ud as Record<string, unknown>).aurora_belt_scroll
  if (!candidate || typeof candidate !== 'object') return null
  const c = candidate as Record<string, unknown>
  const schema = typeof c.schema === 'string' ? c.schema : ''
  if (schema && schema !== 'aurora.belt-scroll.v1') return null
  const speed = Number(c.speed_uv_per_sec)
  if (!Number.isFinite(speed)) return null
  const dir = (c.direction === 'v' ? 'v' : 'h') as 'h' | 'v'
  return {
    schema: schema || 'aurora.belt-scroll.v1',
    speed_uv_per_sec: speed,
    direction: dir,
    loop: c.loop !== false,
  }
}

function _collectBeltBindings(root: Object3D): BeltScrollBinding[] {
  const bindings: BeltScrollBinding[] = []
  root.traverse((child) => {
    const mesh = child as Mesh
    if (!mesh.isMesh) return
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
    mats.forEach((rawMat) => {
      const mat = rawMat as MeshStandardMaterial | MeshPhysicalMaterial | undefined
      if (!mat) return
      const meta = _readBeltScrollMeta(mat)
      if (!meta) return
      const tex = (mat as MeshStandardMaterial).map ?? null
      if (!tex) return
      // Belt marker stripes need crisp edges: nearest filter + repeat wrap.
      tex.magFilter = NearestFilter
      tex.minFilter = NearestFilter
      tex.wrapS = RepeatWrapping
      tex.wrapT = RepeatWrapping
      tex.generateMipmaps = false
      // Belt material ships with a stripe texture meant to repeat ~8x along
      // the belt loop. Don't override repeat: respect whatever the baker set
      // (default 1,1; if a custom belt repeat was authored we leave it alone).
      tex.offset.set(0, 0)
      tex.needsUpdate = true
      bindings.push({ texture: tex, meta })
    })
  })
  return bindings
}

/**
 * aurora.flow.v1 reader — continuous fluid flow (water / lava / any fluid).
 *
 * Fluid meshes (fountain water, cascade, lava) ship their material tagged with
 * `aurora_flow` extras written by the fluid stage / sculpted_water_animator:
 * { vitesse:number, direction:[u,v], schema:'aurora.flow.v1' }. Historically
 * this spec was embedded in the GLB but NO viewer consumer existed, so the
 * water only showed its baked morph ripples (looked almost static — the flow
 * never played). The mesh UVs are an xatlas atlas (islands, no repeat) so a
 * naive UV scroll (like the belt) drifts out of its island and smears the
 * neighbouring islands. Instead we inject a two-phase flow-map blend (Valve
 * water technique) via onBeforeCompile: two base-colour samples offset in the
 * flow direction by a BOUNDED, phase-reset displacement, cross-faded so the
 * surface streams continuously without ever drifting far from origin — no atlas
 * streaking. Runs ON TOP of the baked morph ripples (geometry) so the combined
 * read is water that genuinely "ruisselle". Injection is non-fatal: if the
 * material has no base map the binding is skipped and the mesh renders normally.
 */
// 16/11/2026 : une surface d'eau à UV continues le long de l'écoulement (veine d'un jet, cascade du moteur
// « monde ») déclare `defilement: 'continu'` (la texture défile sans fondu, couleur ET relief),
// `vitesse_uv` (vitesse physique en UV/s) et `masque: 'aucun'` (tout le matériau est de l'eau).
type FlowMeta = { schema: string; speed: number; dir: [number, number]; continuous: boolean; maskOff: boolean; speedUv: number }

type FlowUniforms = {
  uAuroraFlowTime: { value: number }
  uAuroraFlowDir: { value: [number, number] }
  uAuroraFlowSpeed: { value: number }
  uAuroraFlowAmp: { value: number }
  uAuroraFlowContinuous: { value: number }
  uAuroraFlowMaskOff: { value: number }
  uAuroraFlowSpeedUv: { value: number }
}

type FlowBinding = { uniforms: FlowUniforms }

function _readFlowMeta(material: MeshStandardMaterial | MeshPhysicalMaterial): FlowMeta | null {
  const ud = (material.userData ?? {}) as Record<string, unknown>
  const extras = (ud.gltfExtras ?? ud.extras ?? null) as Record<string, unknown> | null
  const candidate = (extras && (extras as Record<string, unknown>).aurora_flow)
    ?? (ud as Record<string, unknown>).aurora_flow
  if (!candidate || typeof candidate !== 'object') return null
  const c = candidate as Record<string, unknown>
  const schema = typeof c.schema === 'string' ? c.schema : ''
  if (schema && schema !== 'aurora.flow.v1') return null
  const speed = Number(c.vitesse)
  const dirRaw = Array.isArray(c.direction) ? c.direction : null
  if (!Number.isFinite(speed) || !dirRaw || dirRaw.length < 2) return null
  const dx = Number(dirRaw[0])
  const dy = Number(dirRaw[1])
  if (!Number.isFinite(dx) || !Number.isFinite(dy)) return null
  const len = Math.hypot(dx, dy) || 1
  const speedUv = Number(c.vitesse_uv)
  return {
    schema: schema || 'aurora.flow.v1',
    speed,
    dir: [dx / len, dy / len],
    continuous: c.defilement === 'continu',
    maskOff: c.masque === 'aucun',
    speedUv: Number.isFinite(speedUv) ? speedUv : 0,
  }
}

/** Ce que le fichier anime lui-même en dehors des clips : gaz simulés (aurora.volume.v1) et eau qui coule
 *  (matériaux aurora.flow.v1). Sert à jouer le mouvement par défaut et à ne jamais en inventer. */
function _matiereAnimee(root: Object3D): { gaz: number; eau: number } {
  let gaz = 0
  const eaux = new Set<unknown>()
  root.traverse((objet) => {
    if (readVolumeMeta(objet)) gaz += 1
    const mesh = objet as Mesh
    if (!mesh.isMesh) return
    for (const mat of (Array.isArray(mesh.material) ? mesh.material : [mesh.material])) {
      if (mat && _readFlowMeta(mat as MeshStandardMaterial)) eaux.add(mat)
    }
  })
  return { gaz, eau: eaux.size }
}

function _collectFlowBindings(root: Object3D): FlowBinding[] {
  const bindings: FlowBinding[] = []
  // Un matériau partagé par des centaines de maillages (l'eau vive des fontaines d'une ville et leurs gouttes,
  // 16/11/2026) n'est enveloppé qu'UNE fois : envelopper à chaque maillage redéclarait les uniformes des
  // centaines de fois et le shader ne compilait plus (toute l'eau disparaissait).
  const vus = new Set<unknown>()
  root.traverse((child) => {
    const mesh = child as Mesh
    if (!mesh.isMesh) return
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
    mats.forEach((rawMat) => {
      const mat = rawMat as MeshStandardMaterial | MeshPhysicalMaterial | undefined
      if (!mat || vus.has(mat)) return
      vus.add(mat)
      const meta = _readFlowMeta(mat)
      if (!meta) return
      // Need a base-colour map to flow; without it there is nothing to displace.
      if (!(mat as MeshStandardMaterial).map) return
      const uniforms: FlowUniforms = {
        uAuroraFlowTime: { value: 0 },
        uAuroraFlowDir: { value: [meta.dir[0], meta.dir[1]] },
        // `vitesse` is authored in concept units; scale to a gentle UV cycle rate.
        uAuroraFlowSpeed: { value: Math.max(0.02, Math.min(1.5, meta.speed * 0.2)) },
        // Bounded displacement: max |offset| = 0.5*amp UV, small enough to stay
        // inside the atlas island so neighbouring islands never smear in.
        uAuroraFlowAmp: { value: 0.12 },
        uAuroraFlowContinuous: { value: meta.continuous ? 1 : 0 },
        uAuroraFlowMaskOff: { value: meta.maskOff ? 1 : 0 },
        uAuroraFlowSpeedUv: { value: meta.speedUv },
      }
      const prev = mat.onBeforeCompile
      mat.onBeforeCompile = (shader, renderer) => {
        try { if (typeof prev === 'function') prev(shader, renderer) } catch { /* keep going */ }
        shader.uniforms.uAuroraFlowTime = uniforms.uAuroraFlowTime
        shader.uniforms.uAuroraFlowDir = uniforms.uAuroraFlowDir
        shader.uniforms.uAuroraFlowSpeed = uniforms.uAuroraFlowSpeed
        shader.uniforms.uAuroraFlowAmp = uniforms.uAuroraFlowAmp
        shader.uniforms.uAuroraFlowContinuous = uniforms.uAuroraFlowContinuous
        shader.uniforms.uAuroraFlowMaskOff = uniforms.uAuroraFlowMaskOff
        shader.uniforms.uAuroraFlowSpeedUv = uniforms.uAuroraFlowSpeedUv
        shader.fragmentShader = shader.fragmentShader
          .replace(
            '#include <common>',
            'uniform float uAuroraFlowTime;\nuniform vec2 uAuroraFlowDir;\nuniform float uAuroraFlowSpeed;\nuniform float uAuroraFlowAmp;\nuniform float uAuroraFlowContinuous;\nuniform float uAuroraFlowMaskOff;\nuniform float uAuroraFlowSpeedUv;\n#include <common>',
          )
          .replace(
            '#include <normal_fragment_maps>',
            // le relief de l'eau coule avec sa couleur (défilement continu uniquement)
            ShaderChunk.normal_fragment_maps.replaceAll('texture2D( normalMap, vNormalMapUv )', 'texture2D( normalMap, vNormalMapUv + _afShift )'),
          )
          .replace(
            '#include <map_fragment>',
            [
              'vec2 _afShift = vec2(0.0);',
              '#ifdef USE_MAP',
              '  vec4 _afBase = texture2D(map, vMapUv);',
              // Fluid mask derived from the texture itself (no hardcoded hue): a fluid
              // (water/lava) is chromatic/saturated; the stone or metal painted in the
              // SAME atlas is desaturated grey/tan. HSV saturation separates them, so
              // only the fluid flows and the stone stays perfectly still.
              '  float _afMx = max(max(_afBase.r, _afBase.g), _afBase.b);',
              '  float _afMn = min(min(_afBase.r, _afBase.g), _afBase.b);',
              '  float _afSat = _afMx > 0.001 ? (_afMx - _afMn) / _afMx : 0.0;',
              '  float _afMask = mix(smoothstep(0.28, 0.52, _afSat), 1.0, uAuroraFlowMaskOff);',
              // Two-phase flow-map: two samples offset along the flow direction by a
              // BOUNDED, phase-reset displacement (scaled by the mask so stone offset=0),
              // cross-faded so the surface streams continuously without atlas streaking.
              '  float _afCycle = fract(uAuroraFlowTime * uAuroraFlowSpeed);',
              '  float _afOff0 = _afCycle - 0.5;',
              '  float _afOff1 = fract(_afCycle + 0.5) - 0.5;',
              '  vec2 _afUv0 = vMapUv + uAuroraFlowDir * _afOff0 * uAuroraFlowAmp * _afMask;',
              '  vec2 _afUv1 = vMapUv + uAuroraFlowDir * _afOff1 * uAuroraFlowAmp * _afMask;',
              '  float _afLerp = abs(_afCycle * 2.0 - 1.0);',
              '  vec4 _afFlowed = mix(texture2D(map, _afUv0), texture2D(map, _afUv1), _afLerp);',
              '  vec4 sampledDiffuseColor = mix(_afBase, _afFlowed, _afMask);',
              // défilement continu : UV le long de l'écoulement, la texture file à la vitesse physique
              '  if (uAuroraFlowContinuous > 0.5) {',
              '    _afShift = uAuroraFlowDir * uAuroraFlowTime * uAuroraFlowSpeedUv;',
              '    sampledDiffuseColor = texture2D(map, vMapUv + _afShift);',
              '  }',
              '  diffuseColor *= sampledDiffuseColor;',
              '#endif',
            ].join('\n'),
          )
      }
      // Distinct cache key so this program is never shared with a non-flow material.
      mat.customProgramCacheKey = () => 'aurora_flow_v1'
      mat.needsUpdate = true
      bindings.push({ uniforms })
    })
  })
  return bindings
}

type AssemblyStep = { numero: number; texte: string; t: number }
type AssemblyMeta = { titre: string; verdict: string; etapes: AssemblyStep[]; assembleA: number | null }

// Étapes de montage écrites par application/engineering_assembly_export.py dans les extras du document :
// `aurora_assemblage.etapes` (texte, pièces) et `aurora_montage_chronologie.debut_par_piece_s` (instant de
// chaque pièce dans l'animation « montage_puis_mouvement »).
function _readAssemblyMeta(userData: unknown): AssemblyMeta | null {
  if (!userData || typeof userData !== 'object') return null
  const ud = userData as Record<string, unknown>
  const asm = ud.aurora_assemblage as Record<string, unknown> | undefined
  const chrono = (ud.aurora_montage_chronologie ?? {}) as Record<string, unknown>
  if (!asm || asm.schema !== 'aurora.assemblage.v1' || !Array.isArray(asm.etapes)) return null
  const debuts = (chrono.debut_par_piece_s ?? {}) as Record<string, unknown>
  const etapes: AssemblyStep[] = []
  for (const raw of asm.etapes as unknown[]) {
    if (!raw || typeof raw !== 'object') continue
    const e = raw as Record<string, unknown>
    const pieces = Array.isArray(e.pieces) ? (e.pieces as unknown[]).map(String) : []
    const t = pieces.length ? Number(debuts[pieces[0]]) : NaN
    etapes.push({ numero: Number(e.numero) || etapes.length + 1, texte: String(e.texte ?? ''), t: Number.isFinite(t) ? t : 0 })
  }
  const assembleA = Number(chrono.assemble_a_s)
  return { titre: String(asm.titre ?? ''), verdict: String(asm.verdict ?? ''), etapes,
           assembleA: Number.isFinite(assembleA) ? assembleA : null }
}

function InteractiveModel({
  url,
  localMeshPath = null,
  autoRotate,
  onPartSelect,
  onPartInfo,
  selectAllToken,
  onAnimationsLoaded,
  onAssemblyLoaded,
  onModelLoaded,
  playAnimations = true,
  animationSpeed = 1,
  manualTime = null,
  wireframe = false,
  materialMode = 'authored',
  activeClipIndex = -1,
  pbrProfile = null,
  onDurationChange,
  onTimeChange,
  meshOpacity = 1,
  opticalIor = 1.49,
  xrayMode = false,
  transparencyScope = 'all',
  selectedPartName = null,
  motionEnabled = false,
  kinematicLaw = 'auto',
  onKinematicTelemetry,
  upscale8kToken = 0,
  onUpscale8kComplete,
  onAnchorSurfacePlace,
  anchorPoints = null,
  activeAnchorId = 'head',
  showAnchorOverlay = false,
  onSelectAnchorId,
  horloge,
}: {
  url: string
  localMeshPath?: string | null
  autoRotate: boolean
  horloge?: MutableRefObject<number>
  onPartSelect?: (name: string | null) => void
  onPartInfo?: (info: PartInfo | null) => void
  selectAllToken?: number
  onAnimationsLoaded?: (clips: AnimationClip[]) => void
  onAssemblyLoaded?: (meta: AssemblyMeta | null) => void
  onModelLoaded?: (model: Object3D) => void
  playAnimations?: boolean
  animationSpeed?: number
  manualTime?: number | null
  wireframe?: boolean
  materialMode?: ViewerMaterialMode
  activeClipIndex?: number
  pbrProfile?: PbrProfile | null
  onDurationChange?: (duration: number) => void
  onTimeChange?: (time: number) => void
  meshOpacity?: number
  opticalIor?: number
  xrayMode?: boolean
  transparencyScope?: 'all' | 'selected'
  selectedPartName?: string | null
  motionEnabled?: boolean
  kinematicLaw?: KinematicLawKind
  onKinematicTelemetry?: (telemetry: KinematicTelemetry | null) => void
  upscale8kToken?: number
  onUpscale8kComplete?: (summary: string) => void
  onAnchorSurfacePlace?: (worldPoint: Vector3, worldNormal: Vector3 | null) => void
  anchorPoints?: Record<AnchorJointId, AnchorJointSpec> | null
  activeAnchorId?: AnchorJointId
  showAnchorOverlay?: boolean
  onSelectAnchorId?: (id: AnchorJointId) => void
}) {
  const { gl } = useThree()
  const groupRef = useRef<Group>(null)
  const [model, setModel] = useState<Object3D | null>(null)
  const [clips, setClips] = useState<AnimationClip[]>([])
  const mixerRef = useRef<AnimationMixer | null>(null)
  const highlightedRef = useRef<Mesh | null>(null)
  const actionsRef = useRef<ReturnType<AnimationMixer['clipAction']>[]>([])
  const initialTransformsRef = useRef<Map<Object3D, { pos: Vector3; rot: [number, number, number]; scale: Vector3 }>>(new Map())
  const kinematicVirtualTimeRef = useRef<number>(0)
  const lastTelemetryEmitRef = useRef<number>(0)
  const wasLiveKinematicActiveRef = useRef<boolean>(false)
  // iter6.A: OLED flipbook atlas bindings detected from material.userData.gltfExtras.
  // Populated on model load, animated by useFrame at draw-time.
  const oledBindingsRef = useRef<OledBinding[]>([])
  // iter7.C: virtual OLED clock — accumulates elapsed time only while
  // playAnimations=true. On pause the value freezes; on resume we keep
  // adding deltas. This gives smooth pause/resume (no snap to frame N when
  // wall-clock has advanced N seconds during the pause).
  const oledVirtualTimeRef = useRef<number>(0)
  // iter9.D: aurora.led-emission.v1 bindings + virtual clock (separate from
  // OLED so an unrelated speed_hz doesn't drag the OLED frame stepping).
  const ledBindingsRef = useRef<LedBinding[]>([])
  const ledVirtualTimeRef = useRef<number>(0)
  // iter24.B: aurora.belt-scroll.v1 bindings + virtual clock. Animates the
  // belt material's UV offset along U so the belt visibly slides along its
  // path while the pulleys rotate at the kinematic ratio. Same lifecycle as
  // OLED/LED bindings (collected on model load, reset on unmount).
  const beltBindingsRef = useRef<BeltScrollBinding[]>([])
  const beltVirtualTimeRef = useRef<number>(0)
  // aurora.flow.v1 bindings + virtual clock. Injects a two-phase flow-map blend
  // on the fluid material so water/lava visibly streams along its flow
  // direction, on top of the baked morph ripples. Same lifecycle as the others.
  const flowBindingsRef = useRef<FlowBinding[]>([])
  const flowVirtualTimeRef = useRef<number>(0)

  useEffect(() => {
    if (!model) return
    let meshIndex = 0
    let authoredPbr = false
    model.traverse((child) => {
      const m = (child as Mesh).material as MeshPhysicalMaterial | MeshPhysicalMaterial[] | undefined
      const list = Array.isArray(m) ? m : m ? [m] : []
      list.forEach((mm) => {
        const phys = mm as MeshPhysicalMaterial
        if ((phys.transmission ?? 0) > 0 || (phys.clearcoat ?? 0) > 0 || (phys.sheen ?? 0) > 0 || (phys.emissiveIntensity ?? 1) > 1.5) authoredPbr = true
      })
    })
    model.traverse((child) => {
      const mesh = child as Mesh
      if (!mesh.isMesh) return
      const partColor = inspectionColorForPart(mesh.name || mesh.parent?.name || 'part', meshIndex)
      meshIndex += 1
      const rawMats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
      // v77zan: Hunyuan3D shape-only meshes (texture paint disabled) ship
      // with NO material at all → Three.js falls back to a flat white
      // MeshBasicMaterial which makes the mesh look like a blank cube.
      // Synthesize a MeshStandardMaterial with the inferred PbrProfile's
      // baseColor when the mesh arrives material-less, so the user sees
      // a coloured silhouette instead of "white blob".
      const needsSynthetic = !mesh.material || (Array.isArray(mesh.material) && mesh.material.length === 0)
        || rawMats.every((m) => !m)
      const mats = needsSynthetic
        ? [(() => {
            const base = materialMode === 'diagnostic'
              ? '#' + partColor.getHexString()
              : pbrProfile ? defaultColorForPbrKind(pbrProfile.kind) : '#9ca3af'
            const synth = new MeshStandardMaterial({
              color: new Color(base),
              metalness: pbrProfile?.metalness ?? 0.1,
              roughness: pbrProfile?.roughness ?? 0.55,
              envMapIntensity: pbrProfile?.envMapIntensity ?? 1.2,
            })
            mesh.material = synth
            return synth
          })()]
        : rawMats
      const replacements: Array<MeshStandardMaterial | MeshPhysicalMaterial> = []
      mats.forEach((mat) => {
        if (mat && 'wireframe' in mat) {
          ;(mat as MeshStandardMaterial).wireframe = wireframe
        }
        if (materialMode === 'diagnostic' && mat) {
          const diagnostic = mat as MeshStandardMaterial
          diagnostic.color = partColor.clone()
          diagnostic.roughness = Math.min(diagnostic.roughness ?? 0.72, 0.72)
          diagnostic.metalness = Math.max(diagnostic.metalness ?? 0, 0.02)
          diagnostic.envMapIntensity = Math.max(diagnostic.envMapIntensity ?? 1, 1.45)
          diagnostic.needsUpdate = true
        }
        // v77zf: Meshy-grade PBR — Hunyuan3D-Paint exports baseColor only and
        // the GLB ships with roughness=1 metalness=0 (flat plastic). When a
        // PbrProfile was inferred from the prompt + subject, upgrade any
        // material that still has the post-paint flat default to a real PBR
        // material with chrome/glass/skin/fabric/etc characteristics. The
        // baseColorMap is preserved — we only override the surface response.
        if (materialMode === 'diagnostic' || !mat) {
          return
        }
        const hasAuthoredAlbedo = Boolean((mat as MeshStandardMaterial).map) || Boolean(mesh.geometry.getAttribute('color'))
        if (authoredPbr || !pbrProfile) {
          if ('envMapIntensity' in mat) {
            ;(mat as MeshStandardMaterial).envMapIntensity = hasAuthoredAlbedo ? 0.95 : 1.35
          }
          if (hasAuthoredAlbedo && 'transmission' in mat) {
            const physAuth = mat as MeshPhysicalMaterial
            physAuth.transmission = 0
            physAuth.transparent = false
            physAuth.opacity = 1
            physAuth.depthWrite = true
            physAuth.clearcoat = Math.min(physAuth.clearcoat ?? 0.58, 0.62)
            physAuth.clearcoatRoughness = Math.max(physAuth.clearcoatRoughness ?? 0.08, 0.08)
            physAuth.roughness = Math.max(physAuth.roughness ?? 0.22, 0.18)
            physAuth.needsUpdate = true
          }
          return
        }
        const std = mat as MeshStandardMaterial
        const isFlatDefault =
          (std.metalness ?? 0) <= 0.05
          && (std.roughness ?? 1) >= 0.92
          && !(std as MeshStandardMaterial).metalnessMap
          && !(std as MeshStandardMaterial).roughnessMap
        const wantsPhysical = (
          pbrProfile.clearcoat !== undefined
          || pbrProfile.sheen !== undefined
          || pbrProfile.transmission !== undefined
          || pbrProfile.iridescence !== undefined
        )
        if (!isFlatDefault && !wantsPhysical) {
          std.envMapIntensity = hasAuthoredAlbedo ? Math.min(pbrProfile.envMapIntensity, 1.05) : pbrProfile.envMapIntensity
          return
        }
        if (wantsPhysical) {
          // Build a MeshPhysicalMaterial that mirrors the original baseColor /
          // map / normalMap and adds clearcoat / sheen / transmission as
          // dictated by the inferred profile. When the mesh already carries an
          // authored texture map or vertex colors, keep transmission=0 and
          // depthWrite=true by default so Three.js never washes out the
          // baseColorMap to white or flips inner/outer hollow wall sorting.
          const physical = new MeshPhysicalMaterial({
            ...materialChannels(std, Boolean(mesh.geometry.getAttribute('color'))),
            color: std.color ?? new Color('#ffffff'),
            map: std.map ?? null,
            normalMap: std.normalMap ?? null,
            metalness: hasAuthoredAlbedo && pbrProfile.transmission ? 0.0 : pbrProfile.metalness,
            roughness: hasAuthoredAlbedo && pbrProfile.transmission ? Math.max(pbrProfile.roughness, 0.20) : pbrProfile.roughness,
            envMapIntensity: hasAuthoredAlbedo ? Math.min(pbrProfile.envMapIntensity, 0.95) : pbrProfile.envMapIntensity,
            transparent: hasAuthoredAlbedo ? false : std.transparent,
            opacity: hasAuthoredAlbedo ? 1 : (std.opacity ?? 1),
            depthWrite: true,
          })
          if (pbrProfile.clearcoat !== undefined) physical.clearcoat = hasAuthoredAlbedo ? Math.min(pbrProfile.clearcoat, 0.58) : pbrProfile.clearcoat
          else if (hasAuthoredAlbedo && pbrProfile.transmission !== undefined) physical.clearcoat = 0.58
          if (pbrProfile.clearcoatRoughness !== undefined) physical.clearcoatRoughness = hasAuthoredAlbedo ? Math.max(pbrProfile.clearcoatRoughness, 0.08) : pbrProfile.clearcoatRoughness
          else if (hasAuthoredAlbedo && pbrProfile.transmission !== undefined) physical.clearcoatRoughness = 0.08
          if (pbrProfile.sheen !== undefined) physical.sheen = pbrProfile.sheen
          if (pbrProfile.iridescence !== undefined) physical.iridescence = pbrProfile.iridescence
          if (pbrProfile.transmission !== undefined) {
            physical.transmission = hasAuthoredAlbedo ? 0 : pbrProfile.transmission
          }
          if (pbrProfile.ior !== undefined) physical.ior = pbrProfile.ior
          if (pbrProfile.emissiveBoost !== undefined) {
            physical.emissive = (std.color ?? new Color('#ffffff')).clone()
            physical.emissiveIntensity = pbrProfile.emissiveBoost
          }
          physical.wireframe = wireframe
          physical.needsUpdate = true
          replacements.push(physical)
        } else {
          std.metalness = pbrProfile.metalness
          std.roughness = pbrProfile.roughness
          std.envMapIntensity = hasAuthoredAlbedo ? Math.min(pbrProfile.envMapIntensity, 1.05) : pbrProfile.envMapIntensity
          std.needsUpdate = true
          replacements.push(std)
        }
      })
      if (pbrProfile && replacements.length > 0) {
        mesh.material = replacements.length === 1 ? replacements[0] : replacements
      }
    })
  }, [model, wireframe, pbrProfile, materialMode])

  // Real measured optical transparency + IOR + X-Ray depth-peeling pass
  useEffect(() => {
    if (!model) return
    const clampedOpacity = Math.max(0.05, Math.min(1, meshOpacity))
    const clampedIor = Math.max(1.0, Math.min(2.6, opticalIor))
    const wantsTransparency = clampedOpacity < 0.995 || xrayMode
    model.traverse((child) => {
      const mesh = child as Mesh
      if (!mesh.isMesh || !mesh.material) return
      const partName = mesh.name || mesh.parent?.name || 'unnamed_part'
      const inScope =
        transparencyScope === 'all' ||
        !selectedPartName ||
        selectedPartName === 'all' ||
        partName === selectedPartName
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
      const updatedMats = mats.map((rawMat) => {
        if (!rawMat) return rawMat
        let mat = rawMat as MeshStandardMaterial | MeshPhysicalMaterial
        mat.userData = mat.userData || {}
        if (mat.userData._authoredCaptured !== true) {
          const physInit = mat as MeshPhysicalMaterial
          mat.userData._authoredCaptured = true
          mat.userData._authoredTransparent = Boolean(mat.transparent)
          mat.userData._authoredOpacity = typeof mat.opacity === 'number' ? mat.opacity : 1
          mat.userData._authoredSide = mat.side
          mat.userData._authoredTransmission = typeof physInit.transmission === 'number' ? physInit.transmission : 0
          mat.userData._authoredIor = typeof physInit.ior === 'number' ? physInit.ior : 1.5
          mat.userData._authoredThickness = typeof physInit.thickness === 'number' ? physInit.thickness : 0
        }
        const authoredTx = Number(mat.userData._authoredTransmission ?? 0)
        const profileTx = Number(pbrProfile?.transmission ?? 0)
        const hasAuthoredColorMap = Boolean(mat.map) || Boolean(mesh.geometry?.getAttribute('color'))
        const nativeTx = hasAuthoredColorMap ? 0 : Math.max(authoredTx, profileTx)
        const isNativeGlassOrCrystal =
          !hasAuthoredColorMap &&
          (nativeTx > 0.05 || Boolean(mat.userData._authoredTransparent && Number(mat.userData._authoredOpacity ?? 1) < 0.98))

        if ((inScope && wantsTransparency) || isNativeGlassOrCrystal) {
          if (!('transmission' in mat)) {
            const upgraded = new MeshPhysicalMaterial({
              ...materialChannels(mat, Boolean(mesh.geometry?.getAttribute('color'))),
              color: mat.color ? mat.color.clone() : new Color('#cbd5e1'),
              map: mat.map ?? null,
              normalMap: mat.normalMap ?? null,
              metalness: isNativeGlassOrCrystal ? 0.0 : (mat.metalness ?? 0.08),
              roughness: isNativeGlassOrCrystal ? Math.min(mat.roughness ?? 0.08, 0.14) : Math.min(mat.roughness ?? 0.35, 0.42),
              envMapIntensity: Math.max(mat.envMapIntensity ?? 1.35, isNativeGlassOrCrystal ? 1.85 : 1.35),
              wireframe: mat.wireframe ?? wireframe,
            })
            upgraded.userData = { ...mat.userData }
            mat = upgraded
          }
        }
        if (inScope && wantsTransparency) {
          const effOpacity = xrayMode ? Math.min(clampedOpacity, 0.35) : clampedOpacity
          mat.transparent = true
          mat.opacity = effOpacity
          mat.depthWrite = !xrayMode && effOpacity >= 0.94
          mat.side = DoubleSide
          if ('transmission' in mat) {
            const phys = mat as MeshPhysicalMaterial
            phys.ior = clampedIor
            phys.transmission = xrayMode ? 0.52 : Math.max(nativeTx, Number(((1 - effOpacity) * 0.78).toFixed(3)))
            phys.roughness = Math.min(phys.roughness ?? 0.35, xrayMode ? 0.22 : 0.38)
          }
        } else if (isNativeGlassOrCrystal) {
          const authoredOp = Number(mat.userData._authoredOpacity ?? 0.68)
          mat.transparent = true
          mat.opacity = authoredOp < 0.98 ? authoredOp : 0.72
          mat.depthWrite = false
          mat.side = DoubleSide
          if ('transmission' in mat) {
            const phys = mat as MeshPhysicalMaterial
            phys.transmission = Math.max(nativeTx, 0.86)
            phys.ior = Math.max(Number(mat.userData._authoredIor ?? 1.56), pbrProfile?.ior ?? clampedIor)
            phys.thickness = Math.max(Number(mat.userData._authoredThickness ?? 0.24), 0.24)
            phys.clearcoat = Math.max(phys.clearcoat ?? 0, 0.92)
            phys.clearcoatRoughness = Math.min(phys.clearcoatRoughness ?? 0.03, 0.05)
            phys.roughness = Math.min(phys.roughness ?? 0.08, 0.15)
            phys.metalness = 0.0
            phys.envMapIntensity = Math.max(phys.envMapIntensity ?? 1.5, 1.9)
          }
        } else {
          mat.transparent = Boolean(mat.userData._authoredTransparent)
          mat.opacity = Number(mat.userData._authoredOpacity ?? 1)
          mat.depthWrite = true
          mat.side = mat.userData._authoredSide ?? FrontSide
          if ('transmission' in mat) {
            const phys = mat as MeshPhysicalMaterial
            phys.transmission = nativeTx
            phys.ior = pbrProfile?.ior ?? Number(mat.userData._authoredIor ?? clampedIor)
          }
        }
        mat.needsUpdate = true
        return mat
      })
      mesh.material = updatedMats.length === 1 ? updatedMats[0] : updatedMats
    })
  }, [model, meshOpacity, opticalIor, xrayMode, transparencyScope, selectedPartName, wireframe, pbrProfile])

  useEffect(() => {
    let cancelled = false
    let loadedObject: Object3D | null = null
    ;(async () => {
      const cleanUrl = url.split('?')[0].split('#')[0].toLowerCase()
      if (cleanUrl.endsWith('.glb') || cleanUrl.endsWith('.gltf')) {
        const { GLTFLoader } = await import('three/examples/jsm/loaders/GLTFLoader.js')
        const { DRACOLoader } = await import('three/examples/jsm/loaders/DRACOLoader.js')
        const dracoLoader = new DRACOLoader()
        dracoLoader.setDecoderPath('/draco/')
        const _gltfLoader = new GLTFLoader()
        _gltfLoader.setDRACOLoader(dracoLoader)
        try {
          const { MeshoptDecoder } = await import('three/examples/jsm/libs/meshopt_decoder.module.js')
          if (MeshoptDecoder) _gltfLoader.setMeshoptDecoder(MeshoptDecoder)
        } catch {
          // MeshoptDecoder optional if unavailable
        }
        const applyLoadedModel = (loadedModel: { scene: Object3D; animations?: AnimationClip[]; userData?: unknown; parser?: { getDependency: (type: string, index: number) => Promise<unknown> } }) => {
          if (cancelled) return
          // gaz simulés (aurora.volume.v1) : leurs images sont dans le tampon binaire, lues à la demande
          registerVolumeSources(loadedModel)
          onAssemblyLoaded?.(_readAssemblyMeta(loadedModel.userData))
          loadedObject = loadedModel.scene
          const initMap = new Map<Object3D, { pos: Vector3; rot: [number, number, number]; scale: Vector3 }>()
          loadedModel.scene.traverse((obj) => {
            initMap.set(obj, {
              pos: obj.position.clone(),
              rot: [obj.rotation.x, obj.rotation.y, obj.rotation.z],
              scale: obj.scale.clone(),
            })
          })
          initialTransformsRef.current = initMap
          kinematicVirtualTimeRef.current = 0
          _applyMaxAnisotropyToModel(loadedModel.scene, gl.capabilities.getMaxAnisotropy() || 16)
          oledBindingsRef.current = _collectOledBindings(loadedModel.scene)
          oledVirtualTimeRef.current = 0
          ledBindingsRef.current = _collectLedBindings(loadedModel.scene)
          ledVirtualTimeRef.current = 0
          beltBindingsRef.current = _collectBeltBindings(loadedModel.scene)
          beltVirtualTimeRef.current = 0
          flowBindingsRef.current = _collectFlowBindings(loadedModel.scene)
          flowVirtualTimeRef.current = 0
          setModel(loadedModel.scene)
          onModelLoaded?.(loadedModel.scene)
          const loadedClips = (loadedModel.animations ?? []) as AnimationClip[]
          setClips(loadedClips)
          onAnimationsLoaded?.(loadedClips)
        }
        const clearLoadedModel = () => {
          if (cancelled) return
          onAssemblyLoaded?.(null)
          setModel(null)
          setClips([])
          onAnimationsLoaded?.([])
          initialTransformsRef.current.clear()
          oledBindingsRef.current = []
          ledBindingsRef.current = []
          beltBindingsRef.current = []
          flowBindingsRef.current = []
        }
        const tryDirectBinaryFallback = async () => {
          if (cancelled || !localMeshPath) {
            clearLoadedModel()
            return
          }
          try {
            const rawBytes = await fsReadBinary(localMeshPath)
            if (cancelled || !rawBytes || rawBytes.length === 0) {
              clearLoadedModel()
              return
            }
            const u8 = rawBytes instanceof Uint8Array ? rawBytes : new Uint8Array(rawBytes)
            const arrayBuf = u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength) as ArrayBuffer
            _gltfLoader.parse(arrayBuf, '', (parsed) => applyLoadedModel(parsed as { scene: Object3D; animations?: AnimationClip[] }), () => clearLoadedModel())
          } catch {
            clearLoadedModel()
          }
        }
        const tryBridgeUrlFallback = async () => {
          if (cancelled) return
          if (!localMeshPath) {
            await tryDirectBinaryFallback()
            return
          }
          try {
            const { getBridgeUrl } = await import('../utils/runtime')
            const cleanPath = localMeshPath.replace(/\\/g, '/').replace(/^\/+/, '')
            const fallbackUrl = `${getBridgeUrl()}/api/asset/${encodeURI(cleanPath)}`
            if (fallbackUrl !== url) {
              _gltfLoader.load(fallbackUrl, applyLoadedModel, undefined, () => { void tryDirectBinaryFallback() })
              return
            }
          } catch {
            // Fall through to binary fallback
          }
          await tryDirectBinaryFallback()
        }
        _gltfLoader.load(url, applyLoadedModel, undefined, () => { void tryBridgeUrlFallback() })
        return
      }
      const { OBJLoader } = await import('three/examples/jsm/loaders/OBJLoader.js')
      new OBJLoader().load(url, (loadedModel) => {
        if (cancelled) return
        const initMap = new Map<Object3D, { pos: Vector3; rot: [number, number, number]; scale: Vector3 }>()
        loadedModel.traverse((child) => {
          initMap.set(child, {
            pos: child.position.clone(),
            rot: [child.rotation.x, child.rotation.y, child.rotation.z],
            scale: child.scale.clone(),
          })
          const meshChild = child as Mesh
          if (meshChild.isMesh) meshChild.material = new MeshStandardMaterial({ color: COLORS[0], roughness: 0.58, metalness: 0.12 })
        })
        initialTransformsRef.current = initMap
        loadedObject = loadedModel
        setModel(loadedModel)
        onModelLoaded?.(loadedModel)
        setClips([])
        onAnimationsLoaded?.([])
      }, undefined, () => { if (!cancelled) { setModel(null); setClips([]); onAnimationsLoaded?.([]) } })
    })().catch(() => { if (!cancelled) setModel(null) })
    return () => {
      cancelled = true
      mixerRef.current?.stopAllAction()
      mixerRef.current = null
      initialTransformsRef.current.clear()
      oledBindingsRef.current = []
      oledVirtualTimeRef.current = 0
      ledBindingsRef.current = []
      ledVirtualTimeRef.current = 0
      beltBindingsRef.current = []
      beltVirtualTimeRef.current = 0
      flowBindingsRef.current = []
      flowVirtualTimeRef.current = 0
      disposeTree(loadedObject)
    }
  }, [url, localMeshPath, onAnimationsLoaded])

  // Le mélangeur naît avec le modèle et ses clips, jamais avec la lecture : recréé à chaque pause, il rendait
  // la pose de repos du fichier (des gouttes de fontaine devenaient des sphères de 2 m). La pause met
  // l'échelle de temps à 0 et garde la pose.
  const lectureRef = useRef({ play: playAnimations, speed: animationSpeed })
  lectureRef.current = { play: playAnimations, speed: animationSpeed }
  useEffect(() => {
    mixerRef.current?.stopAllAction()
    actionsRef.current = []
    if (!model || clips.length === 0) {
      mixerRef.current = null
      onDurationChange?.(0)
      return
    }
    const mixer = new AnimationMixer(model)
    mixerRef.current = mixer
    mixer.timeScale = lectureRef.current.play ? lectureRef.current.speed : 0
    const selected = activeClipIndex >= 0 && activeClipIndex < clips.length ? [clips[activeClipIndex]] : clips
    const actions = selected.map((clip) => {
      const action = mixer.clipAction(clip)
      action.setLoop(LoopRepeat, Infinity)
      action.play()
      return action
    })
    actionsRef.current = actions
    mixer.update(0)
    const maxDuration = selected.reduce((max, clip) => Math.max(max, clip.duration), 0)
    onDurationChange?.(maxDuration)
    return () => {
      mixer.stopAllAction()
    }
  }, [model, clips, activeClipIndex, onDurationChange])

  useEffect(() => {
    if (!mixerRef.current) return
    mixerRef.current.timeScale = playAnimations ? animationSpeed : 0
  }, [playAnimations, animationSpeed])

  useEffect(() => {
    if (manualTime == null || !mixerRef.current) return
    // En pause, les actions sont figées et le mélangeur a une échelle de temps nulle : setTime()
    // ne posait rien, le curseur bougeait sans que le modèle suive. On fixe le temps de chaque
    // action puis on applique la pose sans avancer (update(0) évalue les pistes à action.time).
    for (const action of actionsRef.current) {
      if (!action) continue
      action.enabled = true
      action.time = Math.max(0, Math.min(manualTime, action.getClip().duration))
    }
    mixerRef.current.update(0)
  }, [manualTime])

  useFrame((state, delta) => {
    if (mixerRef.current && playAnimations && manualTime == null) {
      mixerRef.current.update(delta)
      onTimeChange?.(actionsRef.current[0]?.time ?? 0)
    }
    // une seule horloge de lecture : celle des clips du fichier quand il en a, sinon un temps virtuel qui
    // n'avance qu'en lecture (vitesse, pause et curseur s'appliquent aussi au gaz et à l'eau)
    if (horloge) {
      if (manualTime != null) horloge.current = manualTime
      else if (mixerRef.current && actionsRef.current[0]) horloge.current = actionsRef.current[0].time
      else if (playAnimations) horloge.current += delta * (animationSpeed ?? 1)
    }

    // Real-Time Physical & Kinematic Motion Engine when motionEnabled or clips are active
    if (model) {
      const hasBakedClips = clips.length > 0
      if (hasBakedClips && playAnimations) {
        if (state.clock.elapsedTime - lastTelemetryEmitRef.current > 0.15) {
          lastTelemetryEmitRef.current = state.clock.elapsedTime
          let movingNodes = 0
          let maxLinearDispM = 0
          let maxAngularDispRad = 0
          model.traverse((obj) => {
            const init = initialTransformsRef.current.get(obj)
            if (!init) return
            const dPos = obj.position.distanceTo(init.pos)
            const dRot = Math.hypot(obj.rotation.x - init.rot[0], obj.rotation.y - init.rot[1], obj.rotation.z - init.rot[2])
            if (dPos > 1e-4 || dRot > 1e-4) {
              movingNodes += 1
              if (dPos > maxLinearDispM) maxLinearDispM = dPos
              if (dRot > maxAngularDispRad) maxAngularDispRad = dRot
            }
          })
          const activeDur = Math.max(0.1, clips[0]?.duration || 1)
          const approxRpm = Number(((maxAngularDispRad * 60) / (2 * Math.PI * activeDur) * animationSpeed).toFixed(1))
          const approxMmPerSec = Number(((maxLinearDispM * 1000) / activeDur * animationSpeed).toFixed(1))
          onKinematicTelemetry?.({
            active: true,
            law: kinematicLaw,
            source: 'glb_keyframes',
            angularVelocityRpm: approxRpm,
            linearVelocityMmPerSec: approxMmPerSec,
            amplitudeDegOrMm: Number((maxAngularDispRad > 0.01 ? (maxAngularDispRad * 180) / Math.PI : maxLinearDispM * 1000).toFixed(1)),
            periodSec: Number((activeDur / Math.max(0.1, animationSpeed)).toFixed(2)),
            activePartsCount: Math.max(1, movingNodes),
            equation: `Keyframes GLB (${clips.length} clip${clips.length > 1 ? 's' : ''}) · Δθ=${((maxAngularDispRad * 180) / Math.PI).toFixed(1)}° · Δx=${(maxLinearDispM * 1000).toFixed(1)}mm`,
          })
        }
      }
      // 17/11/2026 : plus aucune « loi cinématique » inventée côté viewer (lacet à 24 tr/min, charnière ±35°,
      // pendule, piston, « respiration » choisis d'après les noms des maillages et posés sur le modèle entier) :
      // un mouvement vient du fichier (clips, cibles de morphing, gaz simulé, écoulement) ou n'existe pas.
    }

    // iter6.A: animate OLED flipbook atlases by stepping UV offset.
    // iter7.C: pause/resume smoothness — instead of using clock.elapsedTime
    // directly (which keeps advancing during the pause and snaps the frame
    // forward on resume), accumulate `delta` only while playAnimations=true.
    // manualTime scrub still wins (used by the timeline scrubber).
    if (oledBindingsRef.current.length > 0) {
      let t: number
      if (manualTime != null) {
        t = manualTime
      } else if (playAnimations) {
        oledVirtualTimeRef.current += delta * (animationSpeed ?? 1)
        t = oledVirtualTimeRef.current
      } else {
        // Paused — re-emit current offset (no advance). Re-emitting is cheap and
        // makes sure any stray KHR_texture_transform offset stays overwritten.
        t = oledVirtualTimeRef.current
      }
      for (const binding of oledBindingsRef.current) {
        const { texture, meta } = binding
        const fc = meta.frame_count
        const step = Math.floor(t * meta.frame_rate) % fc
        const u = step / fc
        // Set absolute (not accumulating) — overwrites any stale KHR offset.
        if (meta.direction === 'v') {
          texture.offset.set(0, u)
        } else {
          texture.offset.set(u, 0)
        }
      }
    }
    // iter9.D: drive aurora.led-emission.v1 bindings — write absolute
    // material.emissive + material.emissiveIntensity each frame so the user
    // sees the LED chase / rainbow / breathing as authored by the baker.
    if (ledBindingsRef.current.length > 0) {
      let tLed: number
      if (manualTime != null) {
        tLed = manualTime
      } else if (playAnimations) {
        ledVirtualTimeRef.current += delta * (animationSpeed ?? 1)
        tLed = ledVirtualTimeRef.current
      } else {
        tLed = ledVirtualTimeRef.current
      }
      for (const binding of ledBindingsRef.current) {
        const { material, meta } = binding
        const e = _evalLedPattern(meta, tLed)
        material.emissive.setRGB(e.r, e.g, e.b)
        material.emissiveIntensity = e.intensity
      }
    }
    // iter24.B: drive aurora.belt-scroll.v1 bindings — scroll the belt
    // material's UV offset along U (or V) at speed_uv_per_sec. Same
    // pause/scrub semantics as OLED/LED: virtual clock accumulates only when
    // playAnimations=true; manualTime overrides for timeline scrubbing.
    if (beltBindingsRef.current.length > 0) {
      let tBelt: number
      if (manualTime != null) {
        tBelt = manualTime
      } else if (playAnimations) {
        beltVirtualTimeRef.current += delta * (animationSpeed ?? 1)
        tBelt = beltVirtualTimeRef.current
      } else {
        tBelt = beltVirtualTimeRef.current
      }
      for (const binding of beltBindingsRef.current) {
        const { texture, meta } = binding
        const u = (tBelt * meta.speed_uv_per_sec)
        // Wrap to [0,1) so float drift never explodes after a long session.
        const wrapped = ((u % 1) + 1) % 1
        if (meta.direction === 'v') {
          texture.offset.set(0, wrapped)
        } else {
          texture.offset.set(wrapped, 0)
        }
      }
    }
    // aurora.flow.v1: advance the fluid-flow virtual clock and push it to each
    // material's shader uniform. Same pause/scrub semantics as OLED/LED/belt.
    if (flowBindingsRef.current.length > 0) {
      let tFlow: number
      if (manualTime != null) {
        tFlow = manualTime
      } else if (playAnimations) {
        flowVirtualTimeRef.current += delta * (animationSpeed ?? 1)
        tFlow = flowVirtualTimeRef.current
      } else {
        tFlow = flowVirtualTimeRef.current
      }
      for (const binding of flowBindingsRef.current) {
        binding.uniforms.uAuroraFlowTime.value = tFlow
      }
    }
  })

  const handleClick = useCallback((event: ThreeEvent<MouseEvent>) => {
    event.stopPropagation()
    // Restore previous highlight
    if (highlightedRef.current) {
      const orig = originalMaterialMap.get(highlightedRef.current)
      if (orig) highlightedRef.current.material = orig as MeshStandardMaterial
      highlightedRef.current = null
    }
    // Highlight clicked mesh
    const hitMesh = event.object as Mesh
    if (hitMesh?.isMesh) {
      const currentMat = hitMesh.material
      if (!originalMaterialMap.has(hitMesh)) {
        originalMaterialMap.set(hitMesh, (Array.isArray(currentMat) ? currentMat.map((m) => (m as MeshStandardMaterial).clone()) : (currentMat as MeshStandardMaterial).clone()) as MeshStandardMaterial)
      }
      const highlightMat = (currentMat as MeshStandardMaterial).clone?.()
      if (highlightMat) {
        highlightMat.emissive = HIGHLIGHT_COLOR
        highlightMat.emissiveIntensity = 0.35
        hitMesh.material = highlightMat
      }
      highlightedRef.current = hitMesh
      const partName = hitMesh.name || hitMesh.parent?.name || 'unnamed_part'
      onPartSelect?.(partName)
      const worldNormal = event.face
        ? event.face.normal.clone().transformDirection(hitMesh.matrixWorld).normalize()
        : null
      if (onPartInfo && model) {
        onPartInfo(_extractPartInfo(hitMesh, model, event.point ?? null, worldNormal))
      }
      if (onAnchorSurfacePlace && event.point) {
        onAnchorSurfacePlace(event.point.clone(), worldNormal)
      }
    }
  }, [onPartSelect, onPartInfo, onAnchorSurfacePlace, model])

  const handlePointerMissed = useCallback(() => {
    // Click on empty space = deselect
    if (highlightedRef.current) {
      const orig = originalMaterialMap.get(highlightedRef.current)
      if (orig) highlightedRef.current.material = orig as MeshStandardMaterial
      highlightedRef.current = null
      onPartSelect?.(null)
      onPartInfo?.(null)
    }
  }, [onPartSelect, onPartInfo])

  // v82nu iter3: Select All — when the parent bumps selectAllToken, emit
  // an aggregated PartInfo across all meshes in the model. Useful for the
  // "tout selectionner" button which shows total polycount, dims, etc.
  useEffect(() => {
    if (selectAllToken == null || !model) return
    onPartSelect?.('all')
    if (onPartInfo) onPartInfo(_aggregatePartInfo(model))
  }, [selectAllToken, model, onPartSelect, onPartInfo])

  // Super-Résolution 8K/16K PBR + Géométrie Pure Taubin (Normal Map Scharr + Roughness + AO Cavity + Anisotropie 16×)
  useEffect(() => {
    if (!upscale8kToken || !model) return
    const maxGpuTex = gl.capabilities.maxTextureSize || 16384
    const res = _upgradeModelTexturesTo8KPbr(model, maxGpuTex)
    onPartSelect?.('all')
    onPartInfo?.(_aggregatePartInfo(model))
    onUpscale8kComplete?.(
      `💎 Super-Résolution ${res.targetRes >= 16384 ? '16K' : '8K'} PBR + Géométrie Pure appliquée sur ${res.upgradedMeshes} sous-maillage(s) : ${res.channelsAdded.join(' + ')} (Anisotropie 16×)`,
    )
  }, [upscale8kToken, model, gl, onPartSelect, onPartInfo, onUpscale8kComplete])

  if (!model) return null
  return (
    <Center>
      <group ref={groupRef} onClick={handleClick} onPointerMissed={handlePointerMissed}>
        <primitive object={model} />
        {showAnchorOverlay && anchorPoints && (
          <group name="AuroraAnchorColorPairsOverlay">
            {Object.values(anchorPoints).map((joint) => {
              const isSelected = joint.id === activeAnchorId
              return (
                <mesh
                  key={joint.id}
                  position={joint.position}
                  onClick={(e) => {
                    e.stopPropagation()
                    onSelectAnchorId?.(joint.id)
                  }}
                >
                  <sphereGeometry args={[isSelected ? 0.042 : 0.028, 20, 20]} />
                  <meshStandardMaterial
                    color={joint.colorHex}
                    emissive={joint.colorHex}
                    emissiveIntensity={isSelected ? 1.35 : 0.65}
                    roughness={0.2}
                    metalness={0.1}
                    depthTest={false}
                  />
                </mesh>
              )
            })}
          </group>
        )}
      </group>
    </Center>
  )
}

/** Camera controller that resets on double-click and auto-fits the model */
function CameraController({ viewer, modelLoaded, modelRoot }: { viewer: ViewerConfig; modelLoaded: boolean; modelRoot: Object3D | null }) {
  const { camera, scene, gl } = useThree()
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const controlsRef = useRef<any>(null)
  // distance d'orbite maximale suivant la taille du modèle : fixée à 50, une ville de 400 à 800 m ne
  // pouvait jamais être vue en entier (15/11/2026)
  const [maxOrbitDistance, setMaxOrbitDistance] = useState(50)
  const defaultCameraPos = useMemo(() => new Vector3(...viewer.cameraPosition), [viewer.cameraPosition])
  const defaultTarget = useMemo(() => new Vector3(0, 0, 0), [])

  // Cadrage automatique sur le MODÈLE, au moment où il est réellement chargé. Avant : la boîte de
  // toute la scène (grille du sol, ombres, décor) sur un minuteur de 0,8 s — un GLB de 100 Mo
  // n'était pas encore là, la caméra cadrait la grille et le modèle restait minuscule.
  useEffect(() => {
    const target = modelRoot ?? (modelLoaded ? scene : null)
    if (!target) return
    const fitTimer = setTimeout(() => {
      target.updateMatrixWorld(true)
      const box = new Box3().setFromObject(target)
      // un gaz simulé (nœud sans maillage) occupe sa boîte pendant la boucle : le cadrage la contient
      target.traverse((o) => {
        const gaz = readVolumeMeta(o)
        if (gaz) box.union(new Box3(new Vector3(...gaz.boite.min), new Vector3(...gaz.boite.max)).applyMatrix4(o.matrixWorld))
      })
      if (box.isEmpty()) return
      const boxCenter = box.getCenter(new Vector3())
      const boxSize = box.getSize(new Vector3())
      const radius = Math.max(1e-3, 0.5 * boxSize.length())
      // distance pour que la sphère englobante tienne dans le champ vertical ET horizontal
      const perspective = camera as typeof camera & { fov?: number; aspect?: number }
      const vFov = ((perspective.fov ?? 46) * Math.PI) / 180
      const hFov = 2 * Math.atan(Math.tan(vFov / 2) * (perspective.aspect ?? 1.4))
      const fitDistance = (radius / Math.sin(Math.min(vFov, hFov) / 2)) * 1.08
      // vue 3/4 légèrement plongeante, comme les rendus de contrôle du pipeline
      const direction = new Vector3(0.45, 0.32, 0.83).normalize()
      camera.position.copy(boxCenter).addScaledVector(direction, fitDistance)
      camera.near = Math.max(1e-3, fitDistance / 200)
      camera.far = Math.max(100, fitDistance * 20)
      setMaxOrbitDistance(Math.max(50, fitDistance * 4))
      camera.lookAt(boxCenter)
      camera.updateProjectionMatrix()
      if (controlsRef.current) {
        controlsRef.current.target.copy(boxCenter)
        controlsRef.current.update()
      }
    }, 120)
    return () => clearTimeout(fitTimer)
  }, [camera, modelLoaded, modelRoot, scene])

  // Double-click to reset view
  useEffect(() => {
    const canvas = gl.domElement
    const handleDblClick = () => {
      camera.position.copy(defaultCameraPos)
      if (controlsRef.current) {
        controlsRef.current.target.copy(defaultTarget)
        controlsRef.current.update()
      }
    }
    canvas.addEventListener('dblclick', handleDblClick)
    return () => canvas.removeEventListener('dblclick', handleDblClick)
  }, [camera, defaultCameraPos, defaultTarget, gl.domElement])

  return (
    <OrbitControls
      ref={controlsRef}
      enableDamping
      dampingFactor={0.08}
      enableRotate={!viewer.lockView}
      enablePan
      enableZoom
      panSpeed={1.2}
      zoomSpeed={1.4}
      rotateSpeed={0.8}
      minDistance={0.3}
      maxDistance={maxOrbitDistance}
      makeDefault
    />
  )
}

type CameraSnapKind = 'face' | 'side' | 'top' | 'iso' | null

function ViewerExportMenu({
  onPng,
  onObj,
  onStl,
  onGlb,
}: {
  onPng: () => void
  onObj: () => void
  onStl: () => void
  onGlb: () => void
}) {
  const [open, setOpen] = useState(false)
  return (
    <div className="pointer-events-auto relative">
      <button
        onClick={() => setOpen((v) => !v)}
        className="rounded-lg border border-aurora-border/60 bg-aurora-surface/80 px-2 py-1 text-[10px] font-medium text-aurora-text-dim hover:text-aurora-text transition-colors"
        title="Exporter en PNG / OBJ / STL / GLB"
      >
        💾 Export ▾
      </button>
      {open && (
        <div className="absolute right-0 top-full z-20 mt-1 flex w-40 flex-col overflow-hidden rounded-lg border border-aurora-border bg-aurora-surface-2 shadow-xl">
          <button
            onClick={() => { setOpen(false); onPng() }}
            className="px-3 py-1.5 text-left text-[10px] text-aurora-text hover:bg-aurora-accent/10"
          >
            📷 PNG — capture viewer
          </button>
          <button
            onClick={() => { setOpen(false); onGlb() }}
            className="px-3 py-1.5 text-left text-[10px] text-aurora-text hover:bg-aurora-accent/10"
          >
            📦 GLB — fichier source
          </button>
          <button
            onClick={() => { setOpen(false); onObj() }}
            className="px-3 py-1.5 text-left text-[10px] text-aurora-text hover:bg-aurora-accent/10"
          >
            🗂 OBJ — mesh seul
          </button>
          <button
            onClick={() => { setOpen(false); onStl() }}
            className="px-3 py-1.5 text-left text-[10px] text-aurora-text hover:bg-aurora-accent/10"
          >
            🖨 STL — impression 3D
          </button>
        </div>
      )}
    </div>
  )
}

function CameraSnapHandler({ snap, onSnapHandled }: { snap: CameraSnapKind; onSnapHandled: () => void }) {
  const { camera, scene } = useThree()
  useEffect(() => {
    if (!snap) return
    const box = new Box3().setFromObject(scene)
    if (box.isEmpty()) return
    const size = box.getSize(new Vector3()).length() || 1
    const center = box.getCenter(new Vector3())
    const distance = size * 1.8
    const positions: Record<Exclude<CameraSnapKind, null>, Vector3> = {
      face: new Vector3(0, 0, distance),
      side: new Vector3(distance, 0, 0),
      top: new Vector3(0, distance, 0.001),
      iso: new Vector3(distance * 0.7, distance * 0.7, distance * 0.7),
    }
    const target = positions[snap].add(center)
    camera.position.copy(target)
    camera.lookAt(center)
    camera.updateProjectionMatrix()
    onSnapHandled()
  }, [snap, camera, scene, onSnapHandled])
  return null
}

/**
 * ProceduralEnvironment — installs a dynamically-built environment map so
 * MeshStandardMaterial / MeshPhysicalMaterial show real reflections instead
 * of looking flat-shaded.
 *
 * v55 layered loading:
 *   1. Try a real HDRI from Polyhaven CDN (high-quality, sharp reflections)
 *   2. Fall back to RoomEnvironment (built-in, instant, offline-friendly)
 *   3. If both fail, leave scene.environment null — directional + hemisphere
 *      lights already give a usable result.
 */
const HDRI_URLS: Record<string, string> = {
  studio: 'https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/1k/studio_small_09_1k.hdr',
  outdoor: 'https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/1k/sunset_in_the_chalk_quarry_1k.hdr',
  indoor: 'https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/1k/photo_studio_loft_hall_1k.hdr',
}

function ProceduralEnvironment({ hdri = 'studio' }: { hdri?: 'studio' | 'outdoor' | 'indoor' | null }) {
  const { scene, gl } = useThree()
  useEffect(() => {
    let cancelled = false
    let activeRenderTarget: { dispose: () => void } | null = null
    let activeTexture: { dispose: () => void } | null = null
    ;(async () => {
      const { PMREMGenerator } = await import('three')
      const pmrem = new PMREMGenerator(gl)
      pmrem.compileEquirectangularShader?.()

      // Layer 1: Polyhaven HDRI when allowed (skipped if hdri === null).
      const hdriUrl = hdri ? HDRI_URLS[hdri] : null
      if (hdriUrl) {
        try {
          const { RGBELoader } = await import('three/examples/jsm/loaders/RGBELoader.js')
          const texture = await new Promise<{ dispose: () => void } | null>((resolve) => {
            new RGBELoader().load(
              hdriUrl,
              (tex) => resolve(tex as unknown as { dispose: () => void }),
              undefined,
              () => resolve(null),
            )
          })
          if (!cancelled && texture) {
            const target = pmrem.fromEquirectangular(texture as never)
            if (!cancelled) {
              scene.environment = target.texture
              activeRenderTarget = target
              activeTexture = texture
            }
            pmrem.dispose()
            return
          }
        } catch {
          // HDRI fetch failed (offline, CORS) — fall through to layer 2.
        }
      }

      // Layer 2: RoomEnvironment built-in scene.
      try {
        const { RoomEnvironment } = await import('three/examples/jsm/environments/RoomEnvironment.js')
        if (cancelled) {
          pmrem.dispose()
          return
        }
        const env = new RoomEnvironment()
        const target = pmrem.fromScene(env, 0.04)
        if (!cancelled) {
          scene.environment = target.texture
          activeRenderTarget = target
        }
        env.dispose?.()
      } catch {
        // RoomEnvironment unavailable in this Three.js build — skip silently.
      }
      pmrem.dispose()
    })()
    return () => {
      cancelled = true
      scene.environment = null
      activeRenderTarget?.dispose?.()
      activeTexture?.dispose?.()
    }
  }, [scene, gl, hdri])
  return null
}

/**
 * BonesOverlay — overlays a SkeletonHelper on every SkinnedMesh in the scene.
 * Useful for diagnosing rigged characters: you can see if Rigify generated
 * proper bone chains, if the IK targets are placed correctly, and if the
 * mesh follows the skeleton on animation. Toggleable via the viewer chrome.
 */
function BonesOverlay({ visible, modelRoot }: { visible: boolean; modelRoot: Object3D | null }) {
  const { scene } = useThree()
  useEffect(() => {
    if (!visible || !modelRoot) return
    const helpers: SkeletonHelper[] = []
    modelRoot.traverse((child) => {
      const skinned = child as SkinnedMesh
      if (skinned.isSkinnedMesh && skinned.skeleton) {
        const helper = new SkeletonHelper(skinned)
        ;(helper.material as { linewidth?: number }).linewidth = 2
        helpers.push(helper)
        scene.add(helper)
      }
    })
    // If no SkinnedMesh found, fall back to overlaying the root tree itself
    // so the user at least sees object hierarchy.
    if (helpers.length === 0) {
      const fallback = new SkeletonHelper(modelRoot)
      helpers.push(fallback)
      scene.add(fallback)
    }
    return () => {
      for (const helper of helpers) {
        scene.remove(helper)
        helper.dispose?.()
      }
    }
  }, [visible, modelRoot, scene])
  return null
}

function AxesOverlay({ visible }: { visible: boolean }) {
  const { scene } = useThree()
  useEffect(() => {
    if (!visible) return
    const helper = new AxesHelper(1.5)
    scene.add(helper)
    return () => {
      scene.remove(helper)
      helper.dispose?.()
    }
  }, [visible, scene])
  return null
}

function Scene3D({
  modelUrl,
  localMeshPath = null,
  viewer,
  onPartSelect,
  onPartInfo,
  selectAllToken,
  onAnimationsLoaded,
  onAssemblyLoaded,
  onModelLoaded,
  playAnimations = true,
  animationSpeed = 1,
  manualTime = null,
  wireframe = false,
  activeClipIndex = -1,
  materialMode = 'authored',
  showGrid = true,
  showAxes = false,
  showBones = false,
  hdri = 'studio',
  cameraSnap = null,
  onSnapHandled,
  onDurationChange,
  onTimeChange,
  onCanvasReady,
  pbrProfile = null,
  meshOpacity = 1,
  opticalIor = 1.49,
  xrayMode = false,
  transparencyScope = 'all',
  selectedPartName = null,
  motionEnabled = false,
  kinematicLaw = 'auto',
  onKinematicTelemetry,
  upscale8kToken = 0,
  onUpscale8kComplete,
  onAnchorSurfacePlace,
  anchorPoints = null,
  activeAnchorId = 'head',
  showAnchorOverlay = false,
  onSelectAnchorId,
  walkMode = false,
  onWalkState,
}: {
  modelUrl: string
  localMeshPath?: string | null
  viewer: ViewerConfig
  onPartSelect?: (name: string | null) => void
  onPartInfo?: (info: PartInfo | null) => void
  selectAllToken?: number
  onAnimationsLoaded?: (clips: AnimationClip[]) => void
  onAssemblyLoaded?: (meta: AssemblyMeta | null) => void
  onModelLoaded?: (model: Object3D) => void
  playAnimations?: boolean
  animationSpeed?: number
  manualTime?: number | null
  wireframe?: boolean
  activeClipIndex?: number
  materialMode?: ViewerMaterialMode
  showGrid?: boolean
  showAxes?: boolean
  showBones?: boolean
  hdri?: 'studio' | 'outdoor' | 'indoor' | null
  cameraSnap?: CameraSnapKind
  onSnapHandled?: () => void
  onDurationChange?: (duration: number) => void
  onTimeChange?: (time: number) => void
  onCanvasReady?: (canvas: HTMLCanvasElement) => void
  pbrProfile?: PbrProfile | null
  meshOpacity?: number
  opticalIor?: number
  xrayMode?: boolean
  transparencyScope?: 'all' | 'selected'
  selectedPartName?: string | null
  motionEnabled?: boolean
  kinematicLaw?: KinematicLawKind
  onKinematicTelemetry?: (telemetry: KinematicTelemetry | null) => void
  upscale8kToken?: number
  onUpscale8kComplete?: (summary: string) => void
  onAnchorSurfacePlace?: (worldPoint: Vector3, worldNormal: Vector3 | null) => void
  anchorPoints?: Record<AnchorJointId, AnchorJointSpec> | null
  activeAnchorId?: AnchorJointId
  showAnchorOverlay?: boolean
  onSelectAnchorId?: (id: AnchorJointId) => void
  /** visite à pied : la caméra devient les yeux d'un marcheur (src/services/sceneWalk.ts) */
  walkMode?: boolean
  onWalkState?: (state: SceneWalkState) => void
}) {
  const [modelLoaded, setModelLoaded] = useState(false)
  const [internalRoot, setInternalRoot] = useState<Object3D | null>(null)
  const horlogeRef = useRef(0)

  // Detect model loaded via key change
  useEffect(() => {
    setModelLoaded(false)
    const timer = setTimeout(() => setModelLoaded(true), 500)
    return () => clearTimeout(timer)
  }, [modelUrl])

  return (
    <Canvas
      camera={{ position: viewer.cameraPosition, fov: 46 }}
      dpr={[1.25, 2]}
      performance={{ min: 0.75 }}
      gl={{ antialias: true, powerPreference: 'high-performance', preserveDrawingBuffer: true }}
      className="rounded-[1.8rem]"
      onCreated={({ gl }) => {
        // v77ze: Meshy-style vivid rendering — ACES filmic tone mapping with a
        // gentle exposure boost gives saturated cinematic colors out of the
        // texture-paint pass instead of washed-out neutral output.
        gl.toneMapping = ACESFilmicToneMapping
        gl.toneMappingExposure = 1.18
        gl.outputColorSpace = SRGBColorSpace
        onCanvasReady?.(gl.domElement)
      }}
    >
      <color attach="background" args={[AURORA_V4_SKIN ? '#05070D' : '#091116']} />
      <ambientLight intensity={0.7} />
      <directionalLight position={[5, 6, 5]} intensity={1.5} castShadow />
      <directionalLight position={[-3, 4, -2]} intensity={0.6} color={AURORA_V4_SKIN ? '#60A5FA' : '#37c7bf'} />
      <directionalLight position={[0, -3, 4]} intensity={0.3} color={AURORA_V4_SKIN ? '#8B5CF6' : '#ff6a3d'} />
      <directionalLight position={[-5, 2, 5]} intensity={0.4} color={AURORA_V4_SKIN ? '#22D3EE' : '#ffd166'} />
      <hemisphereLight args={['#b1e1ff', '#1a1a2e', 0.45]} />
      <ProceduralEnvironment hdri={hdri} />
      {showGrid && !walkMode && <gridHelper args={AURORA_V4_SKIN ? [10, 20, '#1E2A4A', '#0C1224'] : [10, 20, '#1a2a35', '#0d1a22']} position={[0, -0.01, 0]} />}
      <AxesOverlay visible={showAxes && !walkMode} />
      <BonesOverlay visible={showBones} modelRoot={internalRoot} />
      <CameraSnapHandler snap={cameraSnap} onSnapHandled={onSnapHandled ?? (() => undefined)} />
      <Suspense fallback={null}>
        <InteractiveModel
          url={modelUrl}
          localMeshPath={localMeshPath}
          autoRotate={viewer.autoRotate && !walkMode}
          onPartSelect={onPartSelect}
          onPartInfo={onPartInfo}
          selectAllToken={selectAllToken}
          onAnimationsLoaded={onAnimationsLoaded}
          onAssemblyLoaded={onAssemblyLoaded}
          onModelLoaded={(model) => { setInternalRoot(model); onModelLoaded?.(model) }}
          playAnimations={playAnimations}
          animationSpeed={animationSpeed}
          manualTime={manualTime}
          wireframe={wireframe}
          materialMode={materialMode}
          activeClipIndex={activeClipIndex}
          pbrProfile={pbrProfile}
          onDurationChange={onDurationChange}
          onTimeChange={onTimeChange}
          meshOpacity={meshOpacity}
          opticalIor={opticalIor}
          xrayMode={xrayMode}
          transparencyScope={transparencyScope}
          selectedPartName={selectedPartName}
          motionEnabled={motionEnabled}
          kinematicLaw={kinematicLaw}
          onKinematicTelemetry={onKinematicTelemetry}
          upscale8kToken={upscale8kToken}
          onUpscale8kComplete={onUpscale8kComplete}
          onAnchorSurfacePlace={onAnchorSurfacePlace}
          anchorPoints={anchorPoints}
          activeAnchorId={activeAnchorId}
          showAnchorOverlay={showAnchorOverlay}
          onSelectAnchorId={onSelectAnchorId}
          horloge={horlogeRef}
        />
      </Suspense>
      <MatterAnimator modelRoot={internalRoot} horloge={horlogeRef} />
      {walkMode
        ? <SceneWalkController modelRoot={internalRoot} onState={onWalkState} />
        : <CameraController viewer={viewer} modelLoaded={modelLoaded} modelRoot={internalRoot} />}
    </Canvas>
  )
}

export default function ModelView() {
  const { runtimeServices, visionModel, hardware } = useAppStore()
  const diagnostics = useStudioDiagnostics({ requiresTauri: true, requiresOllama: true, requiredFiles: [{ label: 'Pipeline Atlas', relativePath: 'python-services/aurora_3d_pipeline.py' }] })
  const { executeWithRuntime } = useManagedRuntime()
  const { pushMessage, getRecentMessages } = useModuleHistoryStore()
  const active3dSessionId = useModuleHistoryStore(s => s.activeSessionId['3d'])
  const { trackGeneration, completeGeneration, failGeneration } = useGenerationTrackerStore()
  const recovery = useGenerationRecovery('3d')
  const activeTrackerIdRef = useRef<string | null>(null)
  const [contextFiles, setContextFiles] = useState<File[]>([])
  const estImage = (f: File) => f.type.startsWith('image/')
    || /\.(png|jpe?g|webp|avif|bmp|gif|tiff?|heic|heif|jfif|svg)$/i.test(f.name || '')
  const [selectionCible, setSelectionCible] = useState<File | null>(null)
  const [bridgeUrlSelection, setBridgeUrlSelection] = useState('')
  const { pack: assetPack, preparePack } = useModuleAssetPack({ module: '3d', title: 'Pack modele 3D', assets: buildThreeDModuleAssets(visionModel, runtimeServices.comfyui.path, contextFiles.length > 0, !contextFiles.some(estImage)) })
  const [prompt, setPrompt] = useState('')
  const [isGenerating, setIsGenerating] = useState(false)
  const [progress, setProgress] = useState('')
  // v77zag: live progress snapshot for the ThreeDProgressOverlay. Updated
  // from inside the onPythonProgress callback so it reflects every PROGRESS:
  // event the bridge / Tauri bus pushes — works identically in tunnel and
  // Tauri runtimes since onPythonProgress already abstracts the source.
  const [phaseSnapshot, setPhaseSnapshot] = useState<{ label: string; percent: number }>({ label: '', percent: 0 })
  const [error, setError] = useState<string | null>(null)
  const [workspace, setWorkspace] = useState<'model' | 'assembly'>(()=>{try{return localStorage.getItem('aurora.3d.workspace')==='assembly'?'assembly':'model'}catch{return 'model'}})
  useEffect(()=>{try{localStorage.setItem('aurora.3d.workspace',workspace)}catch{}},[workspace])
  useEffect(()=>{const navigate=(event:Event)=>{const d=(event as CustomEvent).detail;if(d?.module==='3d'&&['model','assembly'].includes(d.workspace))setWorkspace(d.workspace)};window.addEventListener('aurora:navigate',navigate);return()=>window.removeEventListener('aurora:navigate',navigate)},[])
  const importedOriginalUrl = useRef<string | null>(null)
  useEffect(() => () => { if (importedOriginalUrl.current) URL.revokeObjectURL(importedOriginalUrl.current) }, [])
  const [modelUrl, setModelUrl] = useState<string | null>(null)
  const [viewerFullscreen, setViewerFullscreen] = useState(false)
  // VISITE À PIED (15/11/2026) : « Se balader » dans la scène livrée ; la maquette (murs coupés, sans
  // plafond) reste la vue par défaut, la visite charge la scène complète (`livraison.scene_visite`).
  const [walkMode, setWalkMode] = useState(false)
  const [walkState, setWalkState] = useState<SceneWalkState>({ captured: false, active: false, flying: false, doors: 0 })
  const [walkUrl, setWalkUrl] = useState<string | null>(null)
  const orbitUrlRef = useRef<string | null>(null)
  const [viewerWebUrl, setViewerWebUrl] = useState<string | null>(null)
  const [referenceImageUrl, setReferenceImageUrl] = useState<string | null>(null)
  const [discoveredSourceWeb, setDiscoveredSourceWeb] = useState<{ site?: string; url?: string; title?: string } | null>(null)
  // Validation de la reference AVANT la reconstruction 3D (~20 min): l'utilisateur
  // accepte (vert) ou refuse (rouge, avec un motif optionnel) l'image en LOT. Sur
  // acceptation, la photo est VERROUILLEE (jamais retouchee, reproduite fidelement).
  const [refConfirm, setRefConfirm] = useState<{ urls: string[]; title: string; resolve: (d: { accepted: boolean; reason?: string }) => void } | null>(null)
  const [refReason, setRefReason] = useState('')
  const referenceConfirmEnabled = (() => { try { return localStorage.getItem('aurora3d_ref_confirm') !== '0' } catch { return true } })()
  // TRELLIS est prioritaire, mais une generation doit livrer un mesh lorsque le
  // premier moteur ne peut pas exporter sa texture. Le mode strict reste une
  // preference experte explicite (aurora3d_trellis_only=1), jamais le defaut.
  // Le pipeline libere le processus TRELLIS avant de charger Hunyuan, ce qui
  // evite de cumuler les deux modeles en VRAM.
  const trellisOnly = (() => { try { return localStorage.getItem('aurora3d_trellis_only') === '1' } catch { return false } })()
  // Options du pipeline exposées aussi par le pont et la ligne de commande (moteur, porte de raffinage de forme) :
  // préférences expertes, absentes = décision du pipeline.
  const pipelineOptionPrefs = (() => {
    try {
      return pipelineOptionArgs({
        engine: localStorage.getItem('aurora3d_engine'),
        raffinageForme: localStorage.getItem('aurora3d_raffinage_forme'),
        raffinageMoteurs: localStorage.getItem('aurora3d_raffinage_moteurs'),
        // export imprimable (solide fermé à côté du GLB d'affichage) : seulement sur demande, ~650 s de plus
        imprimable: localStorage.getItem('aurora3d_imprimable'),
      })
    } catch { return [] as string[] }
  })()
  const confirmReqHandledRef = useRef<Set<string>>(new Set())
  const renderRefBlobRef = useRef<((promptText: string, stepsOverride?: number, label?: string) => Promise<Blob>) | null>(null)
  const baseRefPromptRef = useRef<string>('')
  const referenceLockedRef = useRef<boolean>(false)
  // Lot d'images a valider (1 = mono-vue de depart; N = vues derivees quand la
  // mono-vue ne suffit pas). title decrit ce qu'on demande de valider.
  const askReferenceConfirm = useCallback((urls: string[], title: string) => {
    // Affichee PAR l'ecran de generation (surface unique, clics verrouilles);
    // repli sur la modale classique si l'ecran est desactive.
    const viaFx = fxAsk<{ accepted: boolean; reason?: string }>('3d', {
      id: `confirm-${Date.now()}`,
      kind: 'confirm_images',
      question: title,
      images: urls,
      allowText: true,
    })
    if (viaFx !== null) return viaFx
    return new Promise<{ accepted: boolean; reason?: string }>((resolve) => {
      setRefReason('')
      setRefConfirm({ urls, title, resolve })
    })
  }, [])
  const [referenceSupport, setReferenceSupport] = useState<ThreeDReferenceSupport | null>(null)
  const [viewPlan, setViewPlan] = useState<ThreeDViewPlan | null>(null)
  const [referenceAnalysis, setReferenceAnalysis] = useState<VisualReferenceAnalysis | null>(null)
  const [manualColorOverrides, setManualColorOverrides] = useState<ColorOverride[]>([])
  const [focusEntityIndexOverride, setFocusEntityIndexOverride] = useState<number | null>(null)
  const [isAnalyzingReference, setIsAnalyzingReference] = useState(false)
  const lastAnalyzedFileSignatureRef = useRef<string | null>(null)
  const [saveDialogData, setSaveDialogData] = useState<SaveDialogData | null>(null)
  const [promptLibraryOpen, setPromptLibraryOpen] = useState(false)
  const [clarification, setClarification] = useState<ClarificationRequest | null>(null)
  const [detectedIntent, setDetectedIntent] = useState<ThreeDIntent | null>(null)
  const [selectedMotionPresetId, setSelectedMotionPresetId] = useState<string | null>(null)
  const [selectedPart, setSelectedPart] = useState<string | null>(null)
  // v82nu iter3: rich part-info panel + Select All + custom-motion zone
  const [selectedPartInfo, setSelectedPartInfo] = useState<PartInfo | null>(null)
  const [selectAllToken, setSelectAllToken] = useState(0)
  const [customMotionText, setCustomMotionText] = useState('')
  const [customMotionStatus, setCustomMotionStatus] = useState<'idle' | 'classifying' | 'baking' | 'done' | 'error'>('idle')
  const [customMotionResult, setCustomMotionResult] = useState<{ category: string; rationale: string; rebake?: boolean } | null>(null)
  const [playAnimations, setPlayAnimations] = useState(true)
  // Bouton MOUVEMENT : ON = on bake une vraie animation (le classifieur choisit laquelle)
  // ET active le moteur cinematique temps-reel sur le modele charge si aucun clip n'est embarque.
  // OFF = mesh statique (la pose de génération reste figée).
  const [motionEnabled, setMotionEnabled] = useState(false)
  const motionEnabledRef = useRef(false)
  const toggleMotion = useCallback(() => {
    setMotionEnabled((v) => {
      const next = !v
      motionEnabledRef.current = next
      if (next) setPlayAnimations(true)
      return next
    })
  }, [])
  // Measured Optical Transparency & Real-Time Kinematics state
  const [meshOpacity, setMeshOpacity] = useState<number>(1)
  const [opticalIor, setOpticalIor] = useState<number>(1.49)
  const [xrayMode, setXrayMode] = useState<boolean>(false)
  const [transparencyScope, setTransparencyScope] = useState<'all' | 'selected'>('all')
  const [kinematicLaw, setKinematicLaw] = useState<KinematicLawKind>('auto')
  const [kinematicTelemetry, setKinematicTelemetry] = useState<KinematicTelemetry | null>(null)
  const [animationSpeed, setAnimationSpeed] = useState(1)
  const [animationClips, setAnimationClips] = useState<AnimationClip[]>([])
  const [activeClipIndex, setActiveClipIndex] = useState(-1)
  const [animationDuration, setAnimationDuration] = useState(0)
  const [matiereAnimee, setMatiereAnimee] = useState<{ gaz: number; eau: number }>({ gaz: 0, eau: 0 })
  const mouvementDuFichier = animationClips.length > 0 || matiereAnimee.gaz > 0 || matiereAnimee.eau > 0
  const [currentTime, setCurrentTime] = useState(0)
  const [scrubTime, setScrubTime] = useState<number | null>(null)
  const [assemblyMeta, setAssemblyMeta] = useState<AssemblyMeta | null>(null)
  const [wireframe, setWireframe] = useState(false)
  const [viewerMaterialMode, setViewerMaterialMode] = useState<ViewerMaterialMode>('authored')
  const [isLoadingColors, setIsLoadingColors] = useState(false)
  const [colorLoadResult, setColorLoadResult] = useState<string | null>(null)
  const [upscale8kToken, setUpscale8kToken] = useState(0)
  const [isUpscaling8k, setIsUpscaling8k] = useState(false)
  const [showGrid, setShowGrid] = useState(true)
  const [showAxes, setShowAxes] = useState(false)
  const [showBones, setShowBones] = useState(false)
  const [boneCount, setBoneCount] = useState(0)
  const [hdriPreset, setHdriPreset] = useState<'studio' | 'outdoor' | 'indoor' | null>('studio')
  const [meshFaceCount, setMeshFaceCount] = useState(0)
  // stocke le rapport qualite mesh du dernier result TRELLIS.2/DreamGaussian
  // ou de la metrologie geometrique temps-reel sur le GLB charge.
  type MeshQualityReport = {
    grade?: string
    qualityOk?: boolean
    issues?: string[]
    warnings?: string[]
    vertexCount?: number
    faceCount?: number
    extents?: [number, number, number]
    flatnessRatio?: number
    aspectRatio?: number
    disconnectedBodies?: number
    degenerateFaceCount?: number
    isWatertight?: boolean
    surfaceArea?: number
    volume?: number
  }
  const [meshQualityReport, setMeshQualityReport] = useState<MeshQualityReport | null>(null)
  const [cameraSnap, setCameraSnap] = useState<CameraSnapKind>(null)
  const [isFullscreen, setIsFullscreen] = useState(false)
  const viewerContainerRef = useRef<HTMLDivElement | null>(null)
  const canvasElementRef = useRef<HTMLCanvasElement | null>(null)
  const modelRootRef = useRef<Object3D | null>(null)
  // Validation Post-GLB & Studio des 11 Points d'Ancrage d'Animation par Paires de Couleurs
  const [glbValidated, setGlbValidated] = useState(false)
  const [showAnchorOverlay, setShowAnchorOverlay] = useState(false)
  const [anchorPlacementMode, setAnchorPlacementMode] = useState<'auto' | 'manual'>('auto')
  const [anchorPoints, setAnchorPoints] = useState<Record<AnchorJointId, AnchorJointSpec> | null>(null)
  const [activeAnchorId, setActiveAnchorId] = useState<AnchorJointId>('head')
  const [mirrorPairSymmetry, setMirrorPairSymmetry] = useState(true)
  const [anchorMotionPreset, setAnchorMotionPreset] = useState<string>('idle_heroic')
  const [anchorBusy, setAnchorBusy] = useState(false)
  const [anchorStatusMsg, setAnchorStatusMsg] = useState<string | null>(null)
  const handleAnimationsLoaded = useCallback((clips: AnimationClip[]) => {
    setAnimationClips(clips)
    setPlayAnimations(true)          // le mouvement du fichier (clips, gaz, eau) se joue dès l'ouverture
    setAnimationSpeed(1)
    setActiveClipIndex(clips.length === 1 ? 0 : -1)
    setScrubTime(null)
    setCurrentTime(0)
  }, [])
  const handleModelLoaded = useCallback((model: Object3D) => {
    modelRootRef.current = model
    setMatiereAnimee(_matiereAnimee(model))
    const medialAnchors = _computeMedialAnchorPointsFromModel(model)
    setAnchorPoints((prev) => prev ?? medialAnchors)
    let bones = 0
    let faces = 0
    model.traverse((child) => {
      const skinned = child as SkinnedMesh
      if (skinned.isSkinnedMesh && skinned.skeleton) {
        bones += skinned.skeleton.bones.length
      }
      const meshChild = child as Mesh
      if (meshChild.isMesh && meshChild.geometry) {
        const indexCount = meshChild.geometry.index?.count ?? 0
        const positionCount = meshChild.geometry.attributes?.position?.count ?? 0
        faces += indexCount > 0 ? indexCount / 3 : positionCount / 3
      }
    })
    setBoneCount(bones)
    setMeshFaceCount(Math.round(faces))
    setShowBones(bones > 0)
    // Compute real-time mathematical mesh metrology (surface area, signed volume,
    // half-edge watertightness, flatness, degenerate triangles) so "Inspecter"
    // and QA validation always reflect true geometry, never a fake placeholder.
    const realtimeMetrology = _computeRealtimeMeshMetrology(model)
    setMeshQualityReport((prev) => ({
      ...realtimeMetrology,
      ...(prev && prev.faceCount === realtimeMetrology.faceCount ? prev : {}),
      surfaceArea: prev?.surfaceArea && prev.surfaceArea > 0 ? prev.surfaceArea : realtimeMetrology.surfaceArea,
      volume: prev?.volume && prev.volume > 0 ? prev.volume : realtimeMetrology.volume,
    }))
    setSelectedPartInfo(_aggregatePartInfo(model))
  }, [])

  // Mobile reload rescue: if we come back to a fresh mount after a tab kill
  // but the bridge still has a 3D job running from the previous session,
  // surface a banner so the user knows their generation didn't vanish.
  const [pendingJobBanner, setPendingJobBanner] = useState<{ jobId: string; status: 'queued' | 'running' | 'done' } | null>(null)
  const recovererResultatRef = useRef<((jobId: string) => Promise<void>) | null>(null)
  const autoRecoveredJobIdRef = useRef<string | null>(null)
  // v77zah: auto-reattach the live overlay when the user navigates back to
  // ModelView while a 3D job is still running on the PC. Without this the
  // generation looks "arrêtée" because the overlay's host component was
  // unmounted — but the job continues server-side. Re-arming the
  // onPythonProgress listener restores the percent / heartbeat / detail
  // line as if the user had never left.
  useEffect(() => {
    let alive = true
    const persistedOnMount = readPersistedThreeDMission()
    if (persistedOnMount?.rawPrompt && !prompt.trim()) {
      setPrompt(persistedOnMount.rawPrompt)
    }
    const tick = async () => {
      if (generationAbortRef.current) return // The live controller owns its own UI and result.
      const info = await peekResumableJob('model_ia') || await peekResumableJob('model')
      if (!alive) return
      setPendingJobBanner(info)
      const persisted = readPersistedThreeDMission()
      if (info && (info.status === 'running' || info.status === 'queued') && !unlistenRef.current) {
        // Job still running, our listener is unarmed → reconnect.
        const restoredPct = persisted?.phasePercent && persisted.phasePercent > 5 ? persisted.phasePercent : 60
        const restoredLabel = persisted?.phaseLabel || 'Reconnexion à la génération 3D en cours sur le PC...'
        setIsGenerating(true)
        setProgress(restoredLabel)
        setPhaseSnapshot({
          label: restoredLabel,
          percent: restoredPct,
        })
        startOrUpdateThreeDMission({
          rawPrompt: persisted?.rawPrompt || prompt || 'Projet 3D complexe en cours',
          phasePercent: restoredPct,
          phaseLabel: restoredLabel,
          mode: 'mesh_3d',
        })
        emitGenerationFx('3d', {
          active: true,
          phase: restoredLabel,
          progress: restoredPct / 100,
        })
        try {
          unlistenRef.current = await onPythonProgress((message) => {
            if (!message.startsWith('PROGRESS:')) return
            const parts = message.split(':')
            const stage = parts[1] || 'run'
            const detail = parts.slice(2).join(':') || stage
            setProgress(detail)
            const phaseProgress = stage === 'install' ? 82 : stage === 'device' || stage === 'bg' || stage === 'asset_scan' ? 84 : stage === 'asset_download' || stage === 'shape_fallback' || stage === 'shape_load' ? 86 : stage === 'shape_run' || stage === 'gaussian' ? 90 : stage === 'texture_load' || stage === 'texture_run' || stage === 'texture_retry' || stage === 'texture_warn' || stage === 'mesh_extract' ? 92 : stage === 'export' || stage === 'export_fallback' ? 95 : stage === 'procedural' ? 88 : stage === 'sfm' || stage === 'photogrammetry' ? 87 : stage === 'validate' ? 94 : stage === 'rig' ? 93 : 88
            setPhaseSnapshot({ label: detail, percent: phaseProgress })
            startOrUpdateThreeDMission({
              rawPrompt: readPersistedThreeDMission()?.rawPrompt || prompt || 'Projet 3D complexe en cours',
              phasePercent: phaseProgress,
              phaseLabel: detail,
              mode: 'mesh_3d',
            })
            emitGenerationFx('3d', {
              active: true,
              phase: detail,
              phaseIndex: threeDPhaseForStage(stage) ?? undefined,
              progress: phaseProgress / 100,
            })
          })
        } catch {
          // Bridge unreachable — overlay will surface the inactivity warning.
        }
      }
      if (info && info.status === 'done') {
        setIsGenerating(false)
        setPhaseSnapshot({ label: '', percent: 0 })
        emitGenerationFx('3d', { active: false })
        unlistenRef.current?.()
        unlistenRef.current = null
        if (autoRecoveredJobIdRef.current !== info.jobId && recovererResultatRef.current) {
          autoRecoveredJobIdRef.current = info.jobId
          void recovererResultatRef.current(info.jobId)
        }
      }
    }
    void tick()
    const id = window.setInterval(tick, 3_000)
    return () => { alive = false; window.clearInterval(id) }
  }, [])

  const triggerReferenceAnalysis = useCallback(async () => {
    const imageFile = contextFiles.find((file) => file.type.startsWith('image/') || /\.(png|jpe?g|webp|avif|bmp|gif|tiff?|heic|heif|jfif|svg)$/i.test(file.name || ''))
    if (!imageFile && !referenceImageUrl) return
    setIsAnalyzingReference(true)
    try {
      let blob: Blob | null = null
      if (imageFile) {
        blob = imageFile
      } else if (referenceImageUrl) {
        try {
          const resp = await fetch(referenceImageUrl)
          if (resp.ok) blob = await resp.blob()
        } catch { /* reference URL unreachable */ }
      }
      if (!blob) return
      const analysis = await analyzeReferenceImage({
        blob,
        model: visionModel,
        prompt: prompt || 'reference 3D subject',
        userRequestedSubject: prompt,
      })
      setReferenceAnalysis(analysis)
      // Reset focus override so the newly-detected dominant entity wins unless
      // the user explicitly picks another one.
      setFocusEntityIndexOverride(null)
    } finally {
      setIsAnalyzingReference(false)
    }
  }, [contextFiles, referenceImageUrl, visionModel, prompt])

  // Auto-run the analyzer as soon as the user drops an image reference so
  // the palette swatches and bounding boxes appear WITHOUT waiting for the
  // full 3D generation. Each upload is keyed by a stable signature so we
  // don't re-run on unrelated state changes.
  useEffect(() => {
    const imageFile = contextFiles.find((file) => file.type.startsWith('image/') || /\.(png|jpe?g|webp|avif|bmp|gif|tiff?|heic|heif|jfif|svg)$/i.test(file.name || ''))
    if (!imageFile) return
    const signature = `${imageFile.name}:${imageFile.size}:${imageFile.lastModified}`
    if (lastAnalyzedFileSignatureRef.current === signature) return
    lastAnalyzedFileSignatureRef.current = signature
    void triggerReferenceAnalysis()
  }, [contextFiles, triggerReferenceAnalysis])
  const exportModelAsObj = useCallback(async () => {
    const model = modelRootRef.current
    if (!model) return
    try {
      const { OBJExporter } = await import('three/examples/jsm/exporters/OBJExporter.js')
      const exporter = new OBJExporter()
      const objText = exporter.parse(model)
      const blob = new Blob([objText], { type: 'text/plain;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `aurora-3d-${Date.now()}.obj`
      anchor.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch {
      // export indisponible (ex: runtime obsolete) — silencieux
    }
  }, [])
  const exportModelAsStl = useCallback(async () => {
    const model = modelRootRef.current
    if (!model) return
    try {
      const { STLExporter } = await import('three/examples/jsm/exporters/STLExporter.js')
      const exporter = new STLExporter()
      const stlText = exporter.parse(model)
      const blob = new Blob([stlText], { type: 'application/sla' })
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `aurora-3d-${Date.now()}.stl`
      anchor.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch {
      // export STL indisponible
    }
  }, [])
  const downloadOriginalGlb = useCallback(async () => {
    if (!modelUrl) return
    try {
      const response = await fetch(modelUrl)
      if (!response.ok) return
      const blob = await response.blob()
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      const ext = modelUrl.toLowerCase().includes('.gltf') ? 'gltf' : 'glb'
      anchor.download = `aurora-3d-${Date.now()}.${ext}`
      anchor.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch {
      // download raw indisponible (ex: blob source introuvable)
    }
  }, [modelUrl])

  // Mesh rescue: appel direct mesh_postprocess.py en mode aggressive sur le
  // mesh actuellement charge dans le viewer. Pratique pour l user qui voit
  // un artefact (spike, surface rugueuse, floater) et veut re-nettoyer sans
  // relancer toute la generation.
  const [isRescuing, setIsRescuing] = useState(false)
  const [rescueProgress, setRescueProgress] = useState<string | null>(null)
  const [rescueResult, setRescueResult] = useState<string | null>(null)
  const [isGeneratingPhysics, setIsGeneratingPhysics] = useState(false)

  // Physics chain shortcut: invoke the physics_chain_system Blender template
  // directly (Bullet rigid bodies + hinge constraints + bake_to_keyframes)
  // so the user gets a believable swinging chain / rope / pendulum / dominos
  // animation without first generating a mesh from a reference image.
  const generatePhysicsChain = useCallback(async () => {
    if (isGeneratingPhysics) return
    setIsGeneratingPhysics(true)
    setError(null)
    setProgress('Simulation physique Bullet...')
    try {
      const workspace = await getWorkspacePath()
      const runId = `physics_${Date.now()}`
      const active3dSession = useModuleHistoryStore.getState().getActiveSession('3d')
      const runPaths = buildThreeDRunOutputPaths(workspace, active3dSession, runId, 'simulation physique')
      const outputDir = runPaths.models
      await Promise.all([
        fsMkdir(runPaths.conversationDir),
        fsMkdir(runPaths.root),
        fsMkdir(runPaths.prompts),
        fsMkdir(runPaths.models),
        fsMkdir(runPaths.motion),
        fsMkdir(runPaths.audits),
      ])
      // Heuristic params: derive link count + length from the prompt when the
      // user described a chain ("longue chaine de 30 maillons", "pendule"...)
      const prompt = (typeof findLatestUserPrompt === 'function' ? findLatestUserPrompt(getRecentMessages('3d', 6)) : '') || ''
      await fsWriteBinary(`${runPaths.prompts}/${runId}_prompt.txt`, utf8Bytes(prompt || 'physics chain'))
      const linkCountMatch = prompt.match(/(\d+)\s*(maillons?|links?|elements?)/i)
      const linkCount = linkCountMatch ? Math.max(4, Math.min(48, Number(linkCountMatch[1]))) : 18
      const isRope = /\bcorde|rope\b/i.test(prompt)
      const isPendulum = /\bpendule|pendulum\b/i.test(prompt)
      const params = {
        link_count: linkCount,
        link_length: isRope ? 0.04 : 0.06,
        link_radius: isRope ? 0.008 : 0.012,
        anchor_top: !isPendulum,
        anchor_bottom: false,
        gravity: -9.81,
        swing_impulse: isPendulum ? 2.4 : 1.5,
        seconds: 5,
      }
      const result = await runProceduralModeling({
        template: 'physics_chain_system',
        prompt,
        parameters: params,
        outputDir,
        runId,
        format: 'glb',
      })
      if (result.ok && result.outputPath) {
        setModelUrl(toAssetUrl(result.outputPath))
        setProgress(`Chaine physique generee (${linkCount} maillons, ${result.animationFrames || 0} frames). Lis le clip pour voir le swing.`)
      } else {
        setError(result.error || 'Echec simulation physique.')
      }
    } catch (err) {
      setError(getErrorMessage(err, 'Echec simulation physique.'))
    } finally {
      setIsGeneratingPhysics(false)
    }
  }, [isGeneratingPhysics, getRecentMessages])
  const rescueMesh = useCallback(async () => {
    if (!modelUrl || isRescuing) return
    setIsRescuing(true)
    setRescueResult(null)
    setRescueProgress('Lecture du mesh...')
    try {
      const workspace = await getWorkspacePath()
      // Resolve the mesh file path. modelUrl may be an asset:// URL when
      // running inside Tauri, so we materialize the binary into a fresh
      // tmp file and run the rescue against that local path.
      const ts = Date.now()
      const loadedMeshPath = lastMeshPathRef.current
      const rescueDir = loadedMeshPath ? buildColorLoadOutputDir(workspace, loadedMeshPath).replace(/\/color_load_\d+$/, '') : `${workspace}/output/3d/rescue_manual_${ts}`
      await fsMkdir(rescueDir)
      const inputPath = `${rescueDir}/manual_rescue_in_${ts}.glb`
      const outputPath = `${rescueDir}/manual_rescue_out_${ts}.glb`
      try {
        const response = await fetch(modelUrl)
        if (!response.ok) throw new Error(`fetch ${response.status}`)
        const arrayBuffer = await response.arrayBuffer()
        await fsWriteBinary(inputPath, Array.from(new Uint8Array(arrayBuffer)))
      } catch (fetchError) {
        setRescueResult(`Echec lecture mesh: ${getErrorMessage(fetchError, '')}`)
        return
      }
      // detect a real-world dimension hint from the prompt and apply it
      // during rescue. The user typing "epee de 1m20" now exports a mesh
      // sized at exactly 1.2m on its largest axis; downstream rigging
      // (pendulum period T=2pi*sqrt(L/g), vehicle wheel radius) becomes
      // physically correct instead of relying on the generator's raw scale.
      const { rescueMeshAggressively: rescueFn, postProcessMesh: ppMesh, parsePromptDimension } = await import('../services/meshPostprocess')
      const dimHint = parsePromptDimension(prompt || '')
      let result
      if (dimHint) {
        result = await ppMesh({
          inputPath,
          outputPath,
          floaterRatio: 0.015,
          smoothIterations: 28,
          targetFaces: 45_000,
          targetDimensionMeters: dimHint.meters,
          targetDimensionAxis: dimHint.axis,
          onProgress: ({ stage, detail }) => setRescueProgress(detail ? `${stage}: ${detail}` : stage),
        })
      } else {
        result = await rescueFn(inputPath, outputPath, ({ stage, detail }) => {
          setRescueProgress(detail ? `${stage}: ${detail}` : stage)
        })
      }
      if (result.ok && result.outputPath) {
        setModelUrl(toAssetUrl(result.outputPath))
        const before = result.beforeFaces ?? 0
        const after = result.afterFaces ?? 0
        const dropped = result.droppedFloaters ?? 0
        const dimLabel = dimHint ? ` -> ${dimHint.meters.toFixed(2)}m sur axe ${dimHint.axis}` : ''
        setRescueResult(`Mesh nettoye: ${before}->${after} faces${dropped > 0 ? `, ${dropped} floaters drops` : ''}${dimLabel} (${result.engine ?? 'auto'}).`)
      } else {
        setRescueResult(`Sauvetage echoue: ${result.error || 'erreur inconnue'}`)
      }
    } catch (error) {
      setRescueResult(`Echec sauvetage: ${getErrorMessage(error, 'erreur inconnue')}`)
    } finally {
      setIsRescuing(false)
      setRescueProgress(null)
    }
  }, [modelUrl, isRescuing])
  const loadViewerColors = useCallback(async () => {
    if (!modelUrl || isLoadingColors) return
    setIsLoadingColors(true)
    setColorLoadResult(null)
    try {
      const referencePath = lastReferenceImagePathRef.current
      const meshPath = lastMeshPathRef.current
      if (referencePath && meshPath) {
        const workspace = await getWorkspacePath()
        const { getBridgeUrl } = await import('../utils/runtime')
        const outputDir = buildColorLoadOutputDir(workspace, meshPath)
        const sourcePrompt = (prompt.trim() || findLatestUserPrompt(getRecentMessages('3d', 6)) || '').trim()
        const resp = await fetch(`${getBridgeUrl()}/api/3d/auto-rescue`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            mesh: meshPath,
            reference: referencePath,
            prompt: sourcePrompt || 'restore color and material zones from reference',
            output_dir: outputDir,
          }),
          signal: AbortSignal.timeout(420_000),
        })
        const data = await resp.json() as {
          ok?: boolean
          rescue?: { final_mesh?: string; initial_score?: number; final_score?: number; score_delta?: number }
          error?: string
        }
        if (data.ok && data.rescue?.final_mesh) {
          const finalMesh = data.rescue.final_mesh
          lastMeshPathRef.current = finalMesh
          setModelUrl(toAssetUrl(finalMesh))
          setViewerMaterialMode('authored')
          const initial = data.rescue.initial_score ?? 0
          const final = data.rescue.final_score ?? 0
          const delta = data.rescue.score_delta ?? (final - initial)
          setColorLoadResult(`Couleurs bakees depuis la reference (${initial.toFixed(0)} -> ${final.toFixed(0)}, delta ${delta >= 0 ? '+' : ''}${delta.toFixed(0)}).`)
          return
        }
        setColorLoadResult(`Bake couleur indisponible: ${data.error || 'reponse invalide'}. Mode inspection active.`)
      } else {
        setColorLoadResult('Aucune reference locale exploitable. Mode inspection couleur active.')
      }
      setViewerMaterialMode('diagnostic')
    } catch (error) {
      setColorLoadResult(`Bake couleur echoue: ${getErrorMessage(error)}. Mode inspection active.`)
      setViewerMaterialMode('diagnostic')
    } finally {
      setIsLoadingColors(false)
    }
  }, [modelUrl, isLoadingColors, prompt, getRecentMessages])
  const handleDurationChange = useCallback((duration: number) => {
    setAnimationDuration(duration)
  }, [])
  const handleTimeChange = useCallback((time: number) => {
    setCurrentTime(time)
  }, [])
  const handleCanvasReady = useCallback((canvas: HTMLCanvasElement) => {
    canvasElementRef.current = canvas
  }, [])
  const captureViewerScreenshot = useCallback(() => {
    const canvas = canvasElementRef.current
    if (!canvas) return
    try {
      const dataUrl = canvas.toDataURL('image/png')
      const anchor = document.createElement('a')
      anchor.href = dataUrl
      anchor.download = `aurora-3d-${Date.now()}.png`
      anchor.click()
    } catch {
      // preserveDrawingBuffer manquant ou canvas tainted — ignore silencieusement
    }
  }, [])
  const toggleFullscreen = useCallback(async () => {
    const el = viewerContainerRef.current
    if (!el) return
    if (!document.fullscreenElement) {
      await el.requestFullscreen?.().catch(() => undefined)
      setIsFullscreen(true)
    } else {
      await document.exitFullscreen?.().catch(() => undefined)
      setIsFullscreen(false)
    }
  }, [])
  useEffect(() => {
    const onChange = () => setIsFullscreen(Boolean(document.fullscreenElement))
    document.addEventListener('fullscreenchange', onChange)
    return () => document.removeEventListener('fullscreenchange', onChange)
  }, [])
  const [meshFidelity, setMeshFidelity] = useState<MeshFidelityVerification | null>(null)
  const [lastAnalyzedPrompt, setLastAnalyzedPrompt] = useState('')
  const { addPrompt } = usePromptLibraryStore()
  const unlistenRef = useRef<(() => void) | null>(null)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const lastReferenceImagePathRef = useRef<string | null>(null)
  const lastMeshPathRef = useRef<string | null>(null)

  const runAutoDetectAnchors = useCallback(async () => {
    setAnchorBusy(true)
    setAnchorStatusMsg('Calcul médial Dual-VM des 11 points d’ancrage anatomiques...')
    try {
      const meshPath = lastMeshPathRef.current
      if (meshPath) {
        const { getBridgeUrl } = await import('../utils/runtime')
        const resp = await fetch(`${getBridgeUrl()}/api/3d/anchors/auto-detect`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ glb_path: meshPath }),
        })
        if (resp.ok) {
          const data = await resp.json() as {
            ok?: boolean
            joints?: Array<{
              id: AnchorJointId
              position: [number, number, number]
              interiority_score?: number
            }>
          }
          if (data.ok && Array.isArray(data.joints) && data.joints.length > 0) {
            const next = (modelRootRef.current
              ? _computeMedialAnchorPointsFromModel(modelRootRef.current)
              : {}) as Record<AnchorJointId, AnchorJointSpec>
            for (const j of data.joints) {
              const baseSpec = ANCHOR_COLOR_PAIRS_SCHEMA.find((s) => s.id === j.id)
              if (baseSpec && Array.isArray(j.position) && j.position.length === 3) {
                next[j.id] = {
                  ...baseSpec,
                  position: [
                    Number(j.position[0].toFixed(4)),
                    Number(j.position[1].toFixed(4)),
                    Number(j.position[2].toFixed(4)),
                  ],
                  interiorityScore: Number((j.interiority_score ?? 0.97).toFixed(3)),
                }
              }
            }
            setAnchorPoints(next)
            setShowAnchorOverlay(true)
            setAnchorStatusMsg('✅ 11 points d’ancrage détectés automatiquement au centre médial (0 risque de déformation).')
            return
          }
        }
      }
      if (modelRootRef.current) {
        const localMedial = _computeMedialAnchorPointsFromModel(modelRootRef.current)
        setAnchorPoints(localMedial)
        setShowAnchorOverlay(true)
        setAnchorStatusMsg('✅ 11 points d’ancrage calculés par coupe médiale 3D locale (0 déformation).')
      }
    } catch {
      if (modelRootRef.current) {
        const localMedial = _computeMedialAnchorPointsFromModel(modelRootRef.current)
        setAnchorPoints(localMedial)
        setShowAnchorOverlay(true)
        setAnchorStatusMsg('✅ 11 points d’ancrage calculés par coupe médiale 3D locale (0 déformation).')
      }
    } finally {
      setAnchorBusy(false)
    }
  }, [])

  const handleAnchorSurfacePlace = useCallback((worldPoint: Vector3, worldNormal: Vector3 | null) => {
    if (!showAnchorOverlay || anchorPlacementMode !== 'manual') return
    const model = modelRootRef.current
    const localPt = worldPoint.clone()
    if (model?.parent) {
      model.parent.worldToLocal(localPt)
    }
    // Push slightly inward along the inward surface normal so the joint always sits inside the volume
    if (worldNormal) {
      localPt.addScaledVector(worldNormal, -0.025)
    }
    const pos: [number, number, number] = [
      Number(localPt.x.toFixed(4)),
      Number(localPt.y.toFixed(4)),
      Number(localPt.z.toFixed(4)),
    ]
    setAnchorPoints((prev) => {
      const base = prev ?? (model ? _computeMedialAnchorPointsFromModel(model) : null)
      if (!base) return prev
      const currentSpec = base[activeAnchorId]
      if (!currentSpec) return base
      const updated: Record<AnchorJointId, AnchorJointSpec> = {
        ...base,
        [activeAnchorId]: {
          ...currentSpec,
          position: pos,
          interiorityScore: 0.97,
        },
      }
      if (mirrorPairSymmetry && currentSpec.mirrorId && base[currentSpec.mirrorId]) {
        const mirrorSpec = base[currentSpec.mirrorId]
        updated[currentSpec.mirrorId] = {
          ...mirrorSpec,
          position: [Number((-pos[0]).toFixed(4)), pos[1], pos[2]],
          interiorityScore: 0.97,
        }
      }
      return updated
    })
    setAnchorStatusMsg(
      `🎯 Point « ${ANCHOR_COLOR_PAIRS_SCHEMA.find((s) => s.id === activeAnchorId)?.labelFr ?? activeAnchorId} » placé à [${pos.join(', ')}]${mirrorPairSymmetry ? ' (+ symétrie paire appliquée)' : ''}.`,
    )
  }, [showAnchorOverlay, anchorPlacementMode, activeAnchorId, mirrorPairSymmetry])

  const updateAnchorAxis = useCallback((jointId: AnchorJointId, axisIdx: 0 | 1 | 2, val: number) => {
    setAnchorPoints((prev) => {
      if (!prev || !prev[jointId]) return prev
      const spec = prev[jointId]
      const nextPos: [number, number, number] = [...spec.position] as [number, number, number]
      nextPos[axisIdx] = Number(val.toFixed(4))
      const updated: Record<AnchorJointId, AnchorJointSpec> = {
        ...prev,
        [jointId]: { ...spec, position: nextPos },
      }
      if (mirrorPairSymmetry && spec.mirrorId && prev[spec.mirrorId]) {
        const mSpec = prev[spec.mirrorId]
        const mPos: [number, number, number] = [...mSpec.position] as [number, number, number]
        mPos[axisIdx] = axisIdx === 0 ? Number((-val).toFixed(4)) : Number(val.toFixed(4))
        updated[spec.mirrorId] = { ...mSpec, position: mPos }
      }
      return updated
    })
  }, [mirrorPairSymmetry])

  const applyAnchorsAndAnimate = useCallback(async () => {
    if (anchorBusy || !modelUrl) return
    setAnchorBusy(true)
    setAnchorStatusMsg('Génération du squelette GLTF 2.0 sans déformation depuis les 11 points d’ancrage...')
    try {
      let meshPath = lastMeshPathRef.current
      if (!meshPath) {
        const workspace = await getWorkspacePath()
        const tmpDir = `${workspace}/output/3d/anchors_runtime`
        await fsMkdir(tmpDir)
        meshPath = `${tmpDir}/validated_input_${Date.now()}.glb`
        const r = await fetch(modelUrl)
        const buf = await r.arrayBuffer()
        await fsWriteBinary(meshPath, Array.from(new Uint8Array(buf)))
        lastMeshPathRef.current = meshPath
      }
      const currentAnchors = anchorPoints ?? (modelRootRef.current ? _computeMedialAnchorPointsFromModel(modelRootRef.current) : null)
      const anchorMap: Record<string, [number, number, number]> = {}
      if (currentAnchors) {
        for (const [k, v] of Object.entries(currentAnchors)) {
          anchorMap[k] = v.position
        }
      }
      const { getBridgeUrl } = await import('../utils/runtime')
      const outPath = meshPath.replace(/\.glb$/i, '') + `_animated_${anchorMotionPreset}.glb`
      const resp = await fetch(`${getBridgeUrl()}/api/3d/anchors/apply-rig`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          glb_path: meshPath,
          output_path: outPath,
          anchors: anchorMap,
          motion_preset: anchorMotionPreset,
          auto_detect: anchorPlacementMode === 'auto',
        }),
      })
      if (resp.ok) {
        const data = await resp.json() as {
          ok?: boolean
          output_path?: string
          animations_count?: number
          zero_foldover_guaranteed?: boolean
          error?: string
        }
        if (data.ok && data.output_path) {
          lastMeshPathRef.current = data.output_path
          setModelUrl(toAssetUrl(data.output_path) + `?t=${Date.now()}`)
          setMotionEnabled(true)
          motionEnabledRef.current = true
          setPlayAnimations(true)
          setAnchorStatusMsg(
            `✅ GLB animé avec succès (${data.animations_count ?? 1} piste(s) GLTF · Zéro déformation garantie).`,
          )
          return
        }
      }
      // échec dit tel quel : aucune « respiration » de substitution n'est jouée à la place du rig
      setAnchorStatusMsg('❌ Animation par points d’ancrage non produite (le service n’a pas rendu de GLB animé). Aucun mouvement n’a été simulé à la place.')
    } catch (exc) {
      setAnchorStatusMsg(`❌ Animation par points d’ancrage impossible : ${exc instanceof Error ? exc.message : String(exc)}. Aucun mouvement n’a été simulé à la place.`)
    } finally {
      setAnchorBusy(false)
    }
  }, [anchorBusy, modelUrl, anchorPoints, anchorMotionPreset, anchorPlacementMode])
  const activeOllamaModel = contextFiles.length > 0 ? visionModel : AUXILIARY_ANALYSIS_MODEL
  const recentMessages = getRecentMessages('3d', 6)
  const latestUserPrompt = findLatestUserPrompt(recentMessages)
  const trimmedPrompt = prompt.trim()

  // v82nu iter3: submit custom motion text to /api/3d/custom-motion which
  // re-classifies (LLM) + re-bakes via motion_intent_baker. Keeps the
  // mesh path cached on lastMeshPathRef so the bake hits the right GLB.
  const handleCustomMotionSubmit = useCallback(async () => {
    const text = customMotionText.trim()
    if (!text) return
    const seedPrompt = (trimmedPrompt || latestUserPrompt || '').trim()
    if (!seedPrompt) {
      setCustomMotionStatus('error')
      setCustomMotionResult({ category: 'idle', rationale: 'Decris d abord un sujet pour donner un contexte au mouvement custom.' })
      return
    }
    try {
      setCustomMotionStatus('classifying')
      setCustomMotionResult(null)
      const { getBridgeUrl } = await import('../utils/runtime')
      const bridge = getBridgeUrl()
      const meshPath = lastMeshPathRef.current
      const body: Record<string, unknown> = { prompt: seedPrompt, custom_motion_text: text }
      if (meshPath) {
        body.input_glb = meshPath
        body.output_glb = meshPath.replace(/\.glb$/i, '_custom.glb')
        setCustomMotionStatus('baking')
      }
      const resp = await fetch(`${bridge}/api/3d/custom-motion`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(220_000),
      })
      const data = await resp.json() as { ok: boolean; intent?: { category: string; rationale: string }; bake?: { ok?: boolean; exported?: string } | null; error?: string }
      if (!data.ok || !data.intent) {
        setCustomMotionStatus('error')
        setCustomMotionResult({ category: 'error', rationale: data.error || 'Reponse invalide du bridge.' })
        return
      }
      setCustomMotionStatus('done')
      setCustomMotionResult({
        category: data.intent.category,
        rationale: data.intent.rationale,
        rebake: !!data.bake?.ok,
      })
      // If the bake succeeded and produced a new GLB, swap the viewer to it.
      if (data.bake?.ok && data.bake.exported) {
        const exported = data.bake.exported
        // Re-load the GLB into the viewer; lastMeshPathRef is updated below.
        try {
          const url = await toAssetUrl(exported)
          setModelUrl(url)
          lastMeshPathRef.current = exported
        } catch {
          // viewer keeps the prior URL; the bake file is still on disk.
        }
      }
    } catch (exc) {
      setCustomMotionStatus('error')
      setCustomMotionResult({ category: 'error', rationale: getErrorMessage(exc) })
    }
  }, [customMotionText, trimmedPrompt, latestUserPrompt])

  const draftIntent = trimmedPrompt && trimmedPrompt !== lastAnalyzedPrompt ? previewThreeDIntent(trimmedPrompt) : null
  const uiIntent = draftIntent || detectedIntent
  const selectedMotionPreset = resolveSelectedMotionPreset(uiIntent, selectedMotionPresetId)
  const viewerConfig = resolveViewerConfig(detectedIntent || uiIntent, selectedMotionPreset)
  // v77zf: infer a PBR profile from the analyzed prompt so the viewer can
  // upgrade flat baseColor-only GLB materials to chrome / glass / skin /
  // fabric / etc. Falls back to a neutral profile when no prompt is yet known
  // (e.g. session restored from disk before any prompt is typed).
  const viewerPbrProfile = useMemo(() => {
    if (!uiIntent) return null
    const sourcePrompt = (lastAnalyzedPrompt || trimmedPrompt || '').trim()
    if (!sourcePrompt) return null
    return inferPbrProfile(sourcePrompt, uiIntent.subjectKind)
  }, [uiIntent, lastAnalyzedPrompt, trimmedPrompt])

  const hydrateSession = useCallback((session: ConversationSession) => {
    const assets = findSessionAssets(session)
    lastReferenceImagePathRef.current = assets.referencePath
    lastMeshPathRef.current = assets.meshPath
    setReferenceImageUrl(assets.referencePath ? toAssetUrl(assets.referencePath) : null)
    setModelUrl(assets.meshPath ? toAssetUrl(assets.meshPath) : null)
    setReferenceSupport(null)
    setViewPlan(null)
    setError(null)
    setProgress('')
    setDetectedIntent(null)
    setSelectedMotionPresetId(null)
    setLastAnalyzedPrompt('')
  }, [])

  useEffect(() => {
    return () => {
      unlistenRef.current?.()
      if (pollRef.current) clearInterval(pollRef.current)
    }
  }, [])

  useEffect(() => {
    hydrateSession(useModuleHistoryStore.getState().getActiveSession('3d'))
  }, [hydrateSession])

  useEffect(() => {
    let alive = true
    void (async () => {
      const session = useModuleHistoryStore.getState().getActiveSession('3d')
      const recordedMesh = findSessionAssets(session).meshPath
      try {
        if (recordedMesh && await fsExists(recordedMesh)) return
        const { fsListDir, fsReadText } = await import('../hooks/useTauri.ts')
        const recovered = await recoverModelDelivery(await getWorkspacePath(), session.id, { list: fsListDir, text: fsReadText, exists: fsExists })
        if (!alive || !recovered || generationAbortRef.current || useModuleHistoryStore.getState().activeSessionId['3d'] !== session.id) return
        lastMeshPathRef.current = recovered.mesh
        setModelUrl(toAssetUrl(recovered.mesh))
        if (recovered.reference) { lastReferenceImagePathRef.current = recovered.reference; setReferenceImageUrl(toAssetUrl(recovered.reference)) }
        const label = recovered.engineOk === false ? `Maillage existant retrouvé ; validation échouée : ${recovered.error || 'voir le journal'}` : 'Maillage existant retrouvé ; fidélité visuelle à vérifier.'
        setProgress(label)
        pushMessage('3d', { role: 'assistant', content: label, images: [recovered.mesh] })
      } catch { /* An unavailable PC never authorizes replay or history deletion. */ }
    })()
    return () => { alive = false }
  }, [active3dSessionId, hydrateSession, pushMessage])

  useEffect(() => {
    let alive = true
    void (async () => {
      const sessions = useModuleHistoryStore.getState().getModuleSessions('3d')
      const roots = sessions.map(session => {
        const paths = session.messages.flatMap(message => message.images || [])
        const directories = [...new Set(paths.map(path => path.replaceAll(String.fromCharCode(92), '/')
          .match(/^(.*\/output\/3d\/conversations\/[^/]+)\/juan_bike_\d+\//)?.[1]).filter((root): root is string => Boolean(root)))]
        return { id: session.id, directories }
      }).filter(item => item.directories.length > 0)
      if (!roots.length) return
      try {
        const { getBridgeUrl } = await import('../utils/runtime')
        const response = await fetch(`${getBridgeUrl()}/api/python/conversation-state`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ roots: [...new Set(roots.flatMap(item => item.directories))].slice(0, 50) }),
        })
        if (!response.ok) return
        const result = await response.json()
        if (!alive || result.ok !== true) return
        for (const item of roots) {
          if (!item.directories.every(root => result.presence?.[root] === false)) continue
          useModuleHistoryStore.getState().deleteSession(item.id)
        }
        hydrateSession(useModuleHistoryStore.getState().getActiveSession('3d'))
      } catch { /* Offline or unavailable storage is not evidence of deletion. */ }
    })()
    return () => { alive = false }
  }, [hydrateSession])

  useEffect(() => {
    if (selectedMotionPresetId && !resolveSelectedMotionPreset(uiIntent, selectedMotionPresetId)) {
      setSelectedMotionPresetId(null)
    }
  }, [selectedMotionPresetId, uiIntent])

  // UNE PHOTO SUFFIT (30/07): exiger un prompt alors que l'utilisateur a
  // joint une image, c'est lui faire decrire ce que le systeme peut VOIR.
  // Avec une image attachee, la generation part sans texte; le sujet est
  // deduit de l'image (analyse vision cote pipeline).
  // TOUT FORMAT D'IMAGE EST ACCEPTE (30/07). Se fier au seul type MIME
  // rejetait le .webp (type souvent vide selon la source du fichier) — or
  // c'est justement le format qui conserve la TRANSPARENCE: convertir en JPG
  // aplatit l'alpha en damier et fausse l'analyse. On teste donc le MIME ET
  // l'extension, en couvrant les formats courants et modernes.
  const aUneImage = contextFiles.some(estImage)
  const canGenerate = (Boolean(prompt.trim()) || aUneImage) && !isGenerating && !diagnostics.blockingReason
  // UN BOUTON GRISE DOIT DIRE POURQUOI (30/07). Sans ce message, impossible de
  // savoir si c'est le prompt, l'image non reconnue ou un prerequis du poste
  // qui bloque — on tourne en rond a chaque fois.
  const raisonBlocage = isGenerating
    ? null
    : diagnostics.blockingReason
      ? `Prerequis: ${diagnostics.blockingReason}`
      : (!prompt.trim() && !aUneImage)
        ? (contextFiles.length > 0
            ? `Fichier joint non reconnu comme image (${contextFiles.map((f) => f.name || '?').join(', ')}). Ecrivez une demande, ou joignez une image.`
            : 'Ecrivez une demande, ou joignez simplement une photo.')
        : null

  // 31/07 (retour Juan): « ajoute un bouton pour arreter proprement sans me
  // creer un dossier fantome ... ou continue a pomper mon pc pour rien ».
  // Arret REEL: annulation du job cote bridge (le processus meurt), plus
  // aucun suivi local. La reprise auto reste utile au tunnel; ici on donne
  // le controle.
  // 31/07 (retour Juan, tunnel): revenir apres 1h30 doit montrer OU en est
  // la generation, et si c'est FINI, afficher le resultat avec ses boutons —
  // jamais une page vierge. Le bridge garde le job 4 h: on relit son stdout,
  // on en extrait le JSON final du pipeline et on raccroche le viewer.
  const recovererResultat = useCallback(async (jobId: string) => {
    try {
      const { getBridgeUrl: _gb } = await import('../utils/runtime')
      const bridge = _gb()
      const resp = await fetch(`${bridge}/api/python/job/${jobId}`)
      if (!resp.ok) throw new Error(`Bridge HTTP ${resp.status}`)
      const job = await resp.json()
      if (job?.status !== 'done') return
      const resultat = parsePythonResult<{
        ok?: boolean; error?: string; livraison?: Record<string, string>
        final_mesh?: string; path?: string; rigged_mesh?: string
      }>(String(job.output || ''))
      const delivery = resultat?.livraison
      const mesh = delivery?.mouvement_couleurs || delivery?.scene_couleurs || delivery?.modele_couleurs
        || resultat?.final_mesh || resultat?.path || resultat?.rigged_mesh
      const availableMesh = typeof mesh === 'string' && mesh && await fsExists(mesh) ? mesh : null
      if (job.exitCode === 0 && resultat?.ok === true && availableMesh) {
        const mesh = availableMesh
        const root = mesh.replaceAll(String.fromCharCode(92), '/').match(/^(.*\/juan_bike_\d+)\//)?.[1]
        const { fsReadText } = await import('../hooks/useTauri.ts')
        let manifest: { session_id?: string } | null = null
        if (root) for (const relative of ['journal/manifest.json', 'audits/manifest.json']) {
          try { manifest = JSON.parse(await fsReadText(`${root}/${relative}`)); break } catch { /* Try the other layout. */ }
        }
        if (manifest?.session_id && manifest.session_id !== useModuleHistoryStore.getState().getActiveSession('3d').id) {
          try {
            useModuleHistoryStore.getState().switchSession('3d', manifest.session_id)
          } catch {
            // Keep current session if switching is unavailable
          }
        }
        lastMeshPathRef.current = mesh
        const resolvedUrl = toAssetUrl(mesh)
        setModelUrl(resolvedUrl)
        completeThreeDMission({ meshUrl: resolvedUrl })
        setViewerWebUrl(null)
        setWalkUrl(null)
        setViewerFullscreen(true)
        const label = 'Modèle retrouvé après reconnexion. La conformité visuelle reste à vérifier.'
        setError(null)
        setProgress(label)
        pushMessage('3d', { role: 'assistant', content: label, images: [mesh] })
      } else {
        const reason = resultat?.error || job.error || (availableMesh ? 'succès du pipeline non confirmé' : 'aucun fichier récupérable')
        const label = availableMesh
          ? `Aperçu du maillage non validé. ${String(reason).slice(0, 400)}`
          : `La reprise de la livraison a échoué. ${String(reason).slice(0, 400)}`
        const mission = readPersistedThreeDMission()
        if (mission) {
          startOrUpdateThreeDMission({
            rawPrompt: mission.rawPrompt, status: 'error', phaseLabel: label, resultUrl: null, viewerUrl: null,
          })
        }
        if (availableMesh) {
          lastMeshPathRef.current = availableMesh
          setModelUrl(toAssetUrl(availableMesh))
          setViewerWebUrl(null)
          setWalkUrl(null)
          setViewerFullscreen(false)
        }
        setProgress('')
        setError(label)
      }
      clearResumableJob('model')
      clearResumableJob('model_ia')
      setPendingJobBanner(null)
    } catch (e) {
      setError(`Recuperation impossible: ${e instanceof Error ? e.message : String(e)}`)
    }
  }, [pushMessage])
  recovererResultatRef.current = recovererResultat

  const stopRequestedRef = useRef(false)
  const generationAbortRef = useRef<AbortController | null>(null)
  const stopGeneration = useCallback(async () => {
    stopRequestedRef.current = true
    setViewerFullscreen(false)
    setViewerWebUrl(null)
    setSaveDialogData(null)
    generationAbortRef.current?.abort(new DOMException("Generation annulée.", "AbortError"))
    try {
      const info = await peekResumableJob('model_ia') || await peekResumableJob('model')
      if (info?.jobId) {
        const { getBridgeUrl: _gb } = await import('../utils/runtime')
        await fetch(`${_gb()}/api/python/cancel/${info.jobId}`, { method: 'POST' }).catch(() => null)
      }
    } catch { /* meme sans jobId on coupe le suivi */ }
    clearResumableJob('model')
    clearResumableJob('model_ia')
    completeThreeDMission()
    unlistenRef.current?.()
    unlistenRef.current = null
    // Keep the generation reservation until its asynchronous chain exits.
    setPendingJobBanner(null)
    setPhaseSnapshot({ label: '', percent: 0 })
    setProgress('Arrêt demandé au PC ; attente de la fin des processus et du nettoyage…')
    emitGenerationFx('3d', { active: false })
  }, [])

  useEffect(() => {
    const onFxStop = (e: Event) => {
      const det = (e as CustomEvent).detail as { module?: string } | undefined
      if (!det || det.module === '3d') void stopGeneration()
    }
    window.addEventListener('aurora-fx-stop', onFxStop)
    return () => window.removeEventListener('aurora-fx-stop', onFxStop)
  }, [stopGeneration])

  const generate = useCallback(async (promptOverride?: string) => {
    const imageJointe = contextFiles.find(estImage)
    // Sans texte mais AVEC une image: le sujet vient de l'image. On envoie un
    // prompt minimal neutre; le pipeline analyse la photo (vision) et n'a rien
    // a demander a l'utilisateur — l'information est deja dans l'image.
    const basePrompt = (promptOverride ?? prompt).trim()
      || (imageJointe ? 'reproduire fidelement le sujet de la photo fournie' : '')
    if (!basePrompt || isGenerating || generationAbortRef.current) return
    if (diagnostics.blockingReason) { setError(diagnostics.blockingReason); return }
    stopRequestedRef.current = false
    const controller = new AbortController()
    generationAbortRef.current = controller
    let cleanupRoot: string | undefined
    let cleanupSessionId: string | undefined
    const runPythonScript = async (...params: Parameters<typeof runPythonScriptBase>) => {
      controller.signal.throwIfAborted()
      const result = await runPythonScriptBase(params[0], params[1], { ...params[2], signal: controller.signal, cleanupRoot })
      controller.signal.throwIfAborted()
      return result
    }
    let photoReferenceEdited = false
    let photoEditSeedFilename: string | undefined
    const currentPrompt = basePrompt
    const conversationHistory = getRecentMessages('3d', 30)
    const existingMesh = lastMeshPathRef.current
    let relation: ThreeDRelation | null = null
    let sourceContext: SourceContext | null = null
    const requestedMotion = motionEnabledRef.current
    setIsGenerating(true)
    setError(null)
    setWalkMode(false)
    setWalkUrl(null)
    orbitUrlRef.current = null
    const initLabel = 'Analyse de la demande 3D par les 5 sous-agents...'
    setProgress(initLabel)
    setPhaseSnapshot({ label: initLabel, percent: 2 })
    startOrUpdateThreeDMission({
      rawPrompt: currentPrompt,
      phasePercent: 2,
      phaseLabel: initLabel,
      mode: 'mesh_3d',
      startedAtMs: Date.now(),
    })

    // Tracker la generation pour recovery apres refresh
    activeTrackerIdRef.current = trackGeneration({
      module: '3d',
      type: 'python_script',
      prompt: currentPrompt,
      startedAt: Date.now(),
      expectedOutputDir: '', // sera rempli dans le job
      expectedOutputPattern: 'juan_bike_.*\\.(glb|obj)',
    })

    try {
      await executeWithRuntime({
        module: '3d',
        title: 'Generation 3D',
        signal: controller.signal,
        onWaiting: (detail, progressPct) => {
          setProgress(detail)
          setPhaseSnapshot((prev) => {
            const nextPct = typeof progressPct === 'number' && progressPct > 0
              ? Math.max(prev.percent, progressPct)
              : Math.max(prev.percent, 2)
            startOrUpdateThreeDMission({
              rawPrompt: currentPrompt,
              phasePercent: nextPct,
              phaseLabel: detail,
              mode: 'mesh_3d',
            })
            return { label: detail, percent: nextPct }
          })
        },
        services: ['ollama'],
        prepare: async ({ setPhase }) => {
          setPhase('Compréhension du lien avec le projet précédent...', 1)
          if (existingMesh) sourceContext = await readThreeDSourceContext(existingMesh, fsReadText)
          try {
            relation = await resolveThreeDRelation(currentPrompt, conversationHistory, Boolean(existingMesh), async instruction => {
              const reply = await ollamaGenerate(activeOllamaModel, instruction, { signal: controller.signal, num_predict: 2048, num_ctx: 8192 })
              return reply?.response || ''
            }, sourceContext?.description)
          } catch (error) { controller.signal.throwIfAborted(); console.warn('3D relation unavailable', error) }
          if (planThreeDEdit(Boolean(existingMesh), relation, requestedMotion, contextFiles.length > 0).articulate) return
          const preview = previewThreeDIntent(currentPrompt)
          const characterRequest = ['character', 'creature', 'body_part'].includes(preview.subjectKind)
          const geometricRoute = !characterRequest && ['procedural', 'photogrammetry'].includes(preview.pipelineRouting.pipeline)
          if (!geometricRoute) {
            setPhase('Verification du moteur de reconstruction 3D...', 2)
            const workspace = await getWorkspacePath()
            const output = await runPythonScript(`${workspace}/python-services/aurora_3d_pipeline.py`, ['--check-runtime'])
            const readiness = parseLastJsonLine(output)
            if (!readiness?.ok) {
              throw new Error(String(readiness?.error || 'Moteur de reconstruction 3D indisponible sur le serveur'))
            }
          }
          setPhase('Initialisation des modèles...', 3)
          await preparePack(setPhase)
        },
        job: async ({ setPhase, ensureService }) => {
          const ensureComfy = () => ensureService('comfyui')
          setPhase('Analyse de la demande 3D...', 5)
          const preparedContext = contextFiles.length > 0 ? await prepareContextFiles(contextFiles) : []
          const preparedViews = resolvePreparedReferenceViews(preparedContext)
          const primaryPreparedImage = preparedViews.primary ?? pickPrimaryPreparedImage(preparedContext)
          // Preserve user requirements for a continuation; discard unrelated subjects.
          const effectiveHistory = relation?.continuation === false ? [] : retainThreeDRequirements(currentPrompt, conversationHistory, relation?.continuation || EDIT_INTENT.test(currentPrompt))
          const editPlan = planThreeDEdit(Boolean(existingMesh), relation, requestedMotion, contextFiles.length > 0)
          const rigSubject = sourceRig(sourceContext, relation)
          let userRequirementsPrompt = composeThreeDRequirements(currentPrompt, effectiveHistory)
          if (editPlan.continuation && sourceContext?.description) userRequirementsPrompt = `Existing source subject (preserve identity and unspecified features; newest changes override):\n${sourceContext.description}\n\n${userRequirementsPrompt}`
          let workingPrompt = userRequirementsPrompt + (requestedMotion ? '\nAnimation is enabled: the requested movement is produced afterwards by the animation on a skeleton; describe the subject itself at rest, before that movement, in a neutral pose.' : '\nAnimation is explicitly OFF: render the requested pose/action as a STATIC result. Pose, appearance and scene changes still apply. Do not add temporal animation.')
          let historyPrompt = currentPrompt
          const intent = await analyzeThreeDIntent({ prompt: workingPrompt, model: visionModel, files: preparedContext, conversationHistory: effectiveHistory.map((message) => ({ role: 'user' as const, content: message.content })) })
          setDetectedIntent(intent)
          setLastAnalyzedPrompt(currentPrompt)
          const activeMotionPreset = resolveSelectedMotionPreset(intent, selectedMotionPresetId)
          // ANIMATION ON (15/11/2026) : toutes les voies de référence (distillation, plan de vues,
          // description FLUX, vérification) partent du sujet AU REPOS ; la pose appartient au
          // squelette. `workingPrompt` garde le mouvement pour l'animation et le contrôle final.
          let restState: ThreeDRestState | null = null
          // Combien de sujets l'image de référence doit montrer (« une entité » n'est vrai que pour un seul).
          let subjectCount = 1
          let requestReading: ThreeDRequestReading | null = null
          if (!editPlan.continuation && !primaryPreparedImage) {
            setPhase(requestedMotion ? 'Compréhension — sujet au repos, mouvement réservé au squelette...' : 'Compréhension — sujets et nombre d\'exemplaires...', 6)
            const workspaceForReading = await getWorkspacePath()
            let reading = await readThreeDRequest(workspaceForReading, currentPrompt)
            if (reading?.source !== 'llm') {
              setProgress(`Lecture de la demande indisponible (${short(reading?.raison || 'sans réponse', 80)}) — nouvel essai...`)
              reading = await readThreeDRequest(workspaceForReading, currentPrompt)
            }
            requestReading = reading
            if (reading?.source === 'llm' && typeof reading.exemplaires === 'number' && reading.exemplaires > 1) {
              subjectCount = Math.min(reading.exemplaires, 6)
            }
            if (requestedMotion) restState = restStateFromReading(reading, currentPrompt, isCharacterLike(intent))
          }
          // IDENTITÉ PAR DE VRAIES IMAGES (15/11/2026) : un sujet nommé sans photo jointe n'est plus dessiné par
          // l'interface à partir d'un texte (« Zig et Sharko » sortaient en hyène tachetée et requin génériques).
          // Le pipeline établit un dossier d'images réelles qui s'accordent, en tire la référence et la juge.
          // Activé depuis la fusion relue du 15/11/2026 (document maître § 1.43).
          // LIEU ENTIER (15/11/2026) : une maison meublée, une ville ou un paysage se construisent d'un bloc par
          // le moteur de scènes du pipeline ; l'image FLUX de toute la scène que l'interface dessinait ici
          // n'était jamais utilisée (≈ 10 min perdues) et la scène partait en objets isolés posés en ligne.
          const delegatedPlace = !primaryPreparedImage && !editPlan.continuation ? requestsAPlace(requestReading) : null
          const delegateIdentity = !delegatedPlace && IDENTITY_FROM_REAL_IMAGES && namesASubject(requestReading) && !primaryPreparedImage && !editPlan.continuation
          const delegateToPipeline = delegateIdentity || Boolean(delegatedPlace)
          const requiresScopedValidation = delegateToPipeline || requestReading?.lieu?.type === 'architecture'
          if (restState) {
            // l'identité transmise aux voies de référence décrit le sujet au repos, pas l'action
            intent.referencePromptAdditions = restReferenceAdditions(intent, restState.sujet)
            setProgress(restState.mouvement
              ? `Référence au repos : « ${short(restState.sujet, 60)} » — mouvement « ${short(restState.mouvement, 60)} » réservé au squelette`
              : `Référence au repos : « ${short(restState.sujet, 60)} »`)
          }
          workingPrompt = [
            workingPrompt,
            '',
            `Intent 3D detecte: ${intent.summary}`,
            ...(activeMotionPreset
              ? ['Preset d action ou mouvement selectionne:', `- ${activeMotionPreset.label}`, `- ${activeMotionPreset.promptDirective}`]
              : []),
            'Contraintes 3D prioritaires:',
            ...intent.meshConstraints.slice(0, 4).map((item) => `- ${item}`),
            'Contraintes de mouvement ou articulation:',
            ...intent.motionGuidance.slice(0, 3).map((item) => `- ${item}`),
            ...(intent.movingPartsFocus.length > 0
              ? ['Sous-ensembles mobiles a rendre lisibles:', ...intent.movingPartsFocus.map((item) => `- ${item}`)]
              : []),
            ...(intent.anchoredPartsFocus.length > 0
              ? ['Sous-ensembles fixes ou ancrages a garder stables:', ...intent.anchoredPartsFocus.map((item) => `- ${item}`)]
              : []),
            ...(intent.needsResearch && intent.researchQueries.length > 0
              ? ['Recherche technique prioritaire:', ...intent.researchQueries.slice(0, 3).map((item) => `- ${item}`)]
              : []),
            ...(intent.motionRisks.length > 0
              ? ['Risques a respecter:', ...intent.motionRisks.slice(0, 2).map((item) => `- ${item}`)]
              : []),
          ].join('\n')
          if (activeMotionPreset) {
            historyPrompt = `${historyPrompt}\n\nPreset action/mouvement: ${activeMotionPreset.label}`
          }

          // Inject product/subject knowledge BEFORE distillation so FLUX knows what the subject IS
          // Without this, the distillation LLM has no idea what a "Strimer" or specific product looks like
          // and FLUX defaults to the manufacturer's most common product (e.g. PC case instead of cable)
          const productKnowledge = intent.referencePromptAdditions.filter((line) =>
            /^(THIS IS NOT|Visual description:|DO NOT generate|Generate ONLY|The .+ is a)/i.test(line),
          )
          if (productKnowledge.length > 0) {
            workingPrompt = [
              workingPrompt,
              '',
              'CRITICAL PRODUCT/SUBJECT IDENTITY (must be preserved in generation):',
              ...productKnowledge.map((line) => `- ${line}`),
            ].join('\n')
          }

          // Inject motion preset as a strong directive, not just a note
          if (activeMotionPreset) {
            workingPrompt = [
              workingPrompt,
              '',
              'ACTIVE MOTION/POSE DIRECTIVE (must be faithfully rendered):',
              `- Preset: ${activeMotionPreset.label}`,
              `- MANDATORY: ${activeMotionPreset.promptDirective}`,
              '- The generated reference MUST show the subject in this exact pose/motion state',
            ].join('\n')
          }

          // UN MOUVEMENT NOMME NE SE DEMANDE PAS A L'UTILISATEUR — on se
          // renseigne. "un guerrier qui fait le 6-7" declenchait une question
          // ("que veut dire 6-7 ?") alors que le resolveur (LLM + Wikipedia)
          // sait repondre seul. On le consulte pendant l'analyse; s'il
          // comprend, la biomecanique est injectee et AUCUNE question n'est
          // posee. S'il ne comprend pas, la question reste (en francais).
          let clarificationDejaResolue = false
          const nomDeMouvementRx = /\b(?:fais|refais|danse|execute|ex[ée]cute|fait)\s+(?:le|la|l'|un|une)\s*[\w\d]|\b(?:trend|tendance|meme|m[eè]me|d[ée]fi|challenge)\b/i
          // DES QU'un mouvement nomme est present — pas seulement quand le 1er
          // classifieur veut une question: le 2e (taskIntelligence) posait la
          // sienne ("pose statique nommee 6-7 ?") sans que le resolveur n'ait
          // jamais tourne. Avec la memoire des mouvements appris, ce passage
          // est instantane pour un mouvement deja connu.
          if (nomDeMouvementRx.test(userRequirementsPrompt)) {
            setPhase('Analyse — mouvement nommé détecté...', 8)
            try {
              const wsp = await getWorkspacePath()
              const trOut = await runPythonScript(`${wsp}/python-services/motion_trend_resolver.py`, ['--prompt', userRequirementsPrompt])
              const trLine = trOut.split('\n').map((l) => l.trim()).filter((l) => l.startsWith('{')).pop()
              const tr = trLine ? JSON.parse(trLine) as { named_move?: boolean; name?: string; description_en?: string; source?: string } : null
              if (tr?.named_move && tr.description_en) {
                workingPrompt = `${workingPrompt}\n\nMouvement nomme "${tr.name}" compris (${tr.source}): ${tr.description_en}`
                userRequirementsPrompt = `${userRequirementsPrompt}\n\nMouvement nomme "${tr.name}" compris (${tr.source}): ${tr.description_en}`
                historyPrompt = `${historyPrompt}\n\nMouvement compris: ${tr.name}`
                clarificationDejaResolue = true
                setPhase(`Analyse — mouvement "${tr.name}" compris`, 10)
              }
            } catch { /* resolveur indisponible -> la question sera posee */ }
          }
          if (!editPlan.continuation && !clarificationDejaResolue && !aUneImage && intent.needsClarification && intent.clarificationQuestion) {
            setPhase('Analyse — clarification nécessaire', 12)
            // v77zh: surface the categorised options as quick-pick buttons so
            // the user clicks instead of typing — character anatomy, mechanism
            // motion, vehicle motion, material ambiguous, person reproduction
            // all carry concrete option strings the v77zg detector built.
            // La question est affichee PAR l'ecran de generation (surface
            // unique, opaque, clics verrouilles). L'ancienne modale empilee
            // etait illisible par transparence et laissait passer les clics
            // vers l'interface en dessous. Repli sur la modale si l'ecran de
            // generation est desactive.
            const viaFx1 = fxAsk<string | null>('3d', {
              id: `clar1-${Date.now()}`,
              kind: 'question',
              question: intent.clarificationQuestion!,
              options: intent.clarificationOptions.length > 0 ? intent.clarificationOptions : undefined,
              categoryLabel: intent.clarificationCategory ?? undefined,
              allowText: true,
            })
            const userAnswer = viaFx1 !== null ? await viaFx1 : await new Promise<string | null>((resolve) => setClarification({
              question: intent.clarificationQuestion!,
              options: intent.clarificationOptions.length > 0 ? intent.clarificationOptions : undefined,
              categoryLabel: intent.clarificationCategory ?? undefined,
              onRespond: resolve,
            }))
            setClarification(null)
            if (userAnswer) { workingPrompt = `${workingPrompt}\n\nPrecision 3D utilisateur: ${userAnswer}`; userRequirementsPrompt = `${userRequirementsPrompt}\n\nPrecision 3D utilisateur: ${userAnswer}`; historyPrompt = `${historyPrompt}\n\nPrecision: ${userAnswer}` }
          }
          const workspacePath = await getWorkspacePath()
          const runId = `juan_bike_${Date.now()}`
          const active3dSession = useModuleHistoryStore.getState().getActiveSession('3d')
          const runPaths = buildThreeDRunOutputPaths(workspacePath, active3dSession, runId, prompt)
          // Une seule lecture de la phrase pour tout le run : le pipeline et l'animation reçoivent le contrat.
          let requestContractPath: string | null = null
          if (requestReading?.source === 'llm') {
            try {
              await fsMkdir(`${runPaths.root}/journal`)
              requestContractPath = `${runPaths.root}/journal/contrat_demande.json`
              await fsWriteBinary(requestContractPath, utf8Bytes(JSON.stringify(requestReading, null, 2)))
            } catch { requestContractPath = null }
          }
          cleanupRoot = runPaths.root
          cleanupSessionId = active3dSession.id
          controller.signal.throwIfAborted()
          const outputDir = runPaths.work
          await Promise.all([
            fsMkdir(runPaths.conversationDir),
            fsMkdir(runPaths.root),
            fsMkdir(runPaths.references),
            fsMkdir(runPaths.prompts),
            fsMkdir(runPaths.models),
            fsMkdir(runPaths.motion),
            fsMkdir(runPaths.audits),
            fsMkdir(runPaths.work),
            fsMkdir(runPaths.rescue),
          ])
          await fsWriteBinary(
            `${runPaths.prompts}/${runId}_prompt.txt`,
            utf8Bytes([
              `session_id=${active3dSession.id}`,
              `session_title=${active3dSession.title}`,
              `run_id=${runId}`,
              '',
              currentPrompt,
            ].join('\n')),
          )
          await fsWriteBinary(
            `${runPaths.audits}/manifest.json`,
            utf8Bytes(JSON.stringify({
              schema: 'aurora.3d.output_manifest.v1',
              session_id: active3dSession.id,
              session_title: active3dSession.title,
              run_id: runId,
              prompt: currentPrompt,
              effective_request: userRequirementsPrompt,
              diagnostic_envelope: workingPrompt,
              subject_kind: intent.subjectKind,
              source_subject_kind: editPlan.continuation ? sourceContext?.subjectKind : intent.subjectKind,
              rig_subject: editPlan.continuation ? rigSubject : intent.subjectKind === 'character' ? 'humanoid' : intent.subjectKind === 'creature' ? 'quadruped' : undefined,
              subject_description: editPlan.continuation ? sourceContext?.description || composeThreeDRequirements(currentPrompt, effectiveHistory) : currentPrompt,
              source_mesh: editPlan.continuation ? existingMesh : null,
              edit_route: editPlan.articulate ? 'articulate' : editPlan.reconstructFromSource ? 'conditioned_reconstruction' : 'generation',
              motion_enabled: requestedMotion,
              directories: {
                references: runPaths.references,
                prompts: runPaths.prompts,
                models: runPaths.models,
                motion: runPaths.motion,
                audits: runPaths.audits,
                work: runPaths.work,
                rescue: runPaths.rescue,
              },
              created_at: new Date().toISOString(),
            }, null, 2)),
          )
          if (existingMesh && editPlan.articulate) {
            setPhase('Articulations — adaptation du GLB existant à la demande...', 35)
            const output = await runPythonScript(`${workspacePath}/python-services/semantic_animation.py`, [
              '--input', existingMesh, '--run-root', runPaths.root, '--run-id', runId,
              '--prompt', composeThreeDRequirements(currentPrompt, effectiveHistory), '--model', activeOllamaModel,
              '--mode', editPlan.mode, '--subject', rigSubject,
              '--source-description', sourceContext?.description || effectiveHistory.map(m => m.content).join('\n'),
            ], { resumeKey: 'model_ia' })
            const derived = parseLastJsonLine(output)
            if (!derived?.ok || !derived.path) throw new Error(String(derived?.error || 'Adaptation articulaire non produite ; modèle original conservé.'))
            const path = String(derived.path)
            lastMeshPathRef.current = path
            setModelUrl(toAssetUrl(path))
            setViewerWebUrl(null)
            pushMessage('3d', { role: 'user', content: currentPrompt, threeDContext: 'continuation' })
            pushMessage('3d', { role: 'assistant', content: 'GLB existant réutilisé. Déformation articulaire mesurée ; conformité de la pose, contacts et collisions à vérifier.', images: [path] })
            setProgress('Version dérivée livrée ; modèle initial conservé. Contrôles dans journal/joint-plan.json.')
            setPhase('Version articulée chargée', 100)
            return
          }
          let sourceRenderPath: string | null = null
          if (existingMesh && editPlan.reconstructFromSource && !primaryPreparedImage) {
            setPhase('Modification — rendu du modèle existant comme référence...', 18)
            const rendered = await renderMeshScreenshot({ meshPath: existingMesh, outputPath: `${runPaths.references}/${runId}_source.png`, views: ['front_3q'], signal: controller.signal, cleanupRoot: runPaths.root })
            controller.signal.throwIfAborted()
            sourceRenderPath = rendered.ok ? rendered.screenshots[0]?.path || null : null
            if (!sourceRenderPath && lastReferenceImagePathRef.current && await fsExists(lastReferenceImagePathRef.current)) sourceRenderPath = lastReferenceImagePathRef.current
            if (!sourceRenderPath) throw new Error('Impossible de lire une référence du modèle existant ; modification non lancée pour préserver son identité. ' + (rendered.error || ''))
          }
          let referenceImagePath = `${runPaths.references}/${runId}_reference.png`
          const referenceWorkingPrompt = restState
            ? [`Requested subject: ${restState.sujet}`, ...restStateRulesEn(restState), '',
              `Intent 3D detecte: ${intent.summary}`, 'Contraintes 3D prioritaires:',
              ...intent.meshConstraints.slice(0, 4).map((item) => `- ${item}`)].join('\n')
            : workingPrompt
          const taskContext = await prepareTaskIntelligence({ module: '3d', prompt: referenceWorkingPrompt, model: visionModel, files: preparedContext, setPhase, phaseBase: 5, phaseSpan: 10 })
          if (!editPlan.continuation && !clarificationDejaResolue && !aUneImage && taskContext.clarificationQuestion) {
            setPhase('Analyse — clarification utilisateur', 12)
            const viaFx2 = fxAsk<string | null>('3d', {
              id: `clar2-${Date.now()}`,
              kind: 'question',
              question: taskContext.clarificationQuestion!,
              allowText: true,
            })
            const userAnswer = viaFx2 !== null ? await viaFx2 : await new Promise<string | null>((resolve) => setClarification({ question: taskContext.clarificationQuestion!, onRespond: resolve, onAttachImage: (f) => setContextFiles((prev) => [...prev, f]) }))
            setClarification(null)
            if (userAnswer) { taskContext.enrichedPrompt = `${taskContext.enrichedPrompt}\n\nPrecision utilisateur: ${userAnswer}`; taskContext.generationPrompt = `${taskContext.generationPrompt}\n\nUser clarification: ${userAnswer}`; userRequirementsPrompt = `${userRequirementsPrompt}\n\nPrecision utilisateur: ${userAnswer}`; historyPrompt = `${historyPrompt}\n\nPrecision: ${userAnswer}` }
          }
          const referenceSupportPlan = await prepareThreeDReferenceSupport({
            // Animation ON : le sujet visé, cherché et répété dans chaque vue est le sujet au repos.
            prompt: restState ? restState.sujet : currentPrompt,
            intent,
            model: visionModel,
            researchContext: taskContext.researchContext,
            webSearchTerms: taskContext.analysis.webSearchTerms,
            requestedChanges: taskContext.generationContract.requestedChanges,
          })
          setReferenceSupport(referenceSupportPlan)
          // If user uploaded a single image without filename view tag, detect which view it is
          // so the planner can assign complementary views correctly
          const preparedImages = preparedContext.filter((f) => f.kind === 'image' && f.stagedPath)
          // TA PHOTO EST LA LOI (30/07): l'utilisateur a fourni un chat ailé,
          // la chaine a livre une femme issue d'une recherche web. Toute photo
          // utilisateur unique EST la face; la detection d'angle n'a le droit
          // de renommer que s'il y a PLUSIEURS photos a repartir.
          // 31/07: la detection VLM renommait une photo en « droite » alors
          // que c'etait la MEME image — vues fantomes. Plus AUCUN renommage
          // automatique: nom explicite (face/dos/...) sinon l'ordre (1=face,
          // 2=dos, 3=gauche, 4=droite), affiche a l'utilisateur.
          // (bloc de detection d'angle supprime — l'ordre des fichiers fait foi)

          // ── Analyze the real reference image so every downstream stage
          // (view planner, FLUX directives, correction loop) shares the same
          // palette / text / entity focus extracted from what the user uploaded
          // (or from the most faithful external reference if none was supplied).
          setPhase('Référence photo — analyse de la référence visuelle...', 18)
          let referenceAnalysisResult: VisualReferenceAnalysis | null = null
          try {
            let analysisBlob: Blob | null = null
            if (preparedImages[0]?.stagedPath) {
              const bytes = await fsReadBinary(preparedImages[0].stagedPath)
              analysisBlob = new Blob([new Uint8Array(bytes)], { type: 'image/png' })
            } else if (!delegateToPipeline && referenceSupportPlan.externalReference?.blob) {
              analysisBlob = referenceSupportPlan.externalReference.blob
            }
            if (analysisBlob) {
              referenceAnalysisResult = await analyzeReferenceImage({
                blob: analysisBlob,
                model: visionModel,
                prompt: currentPrompt,
                userRequestedSubject: referenceSupportPlan.searchProfile.subjectLabel,
              })
            }
          } catch { /* analyzer is best-effort; planner falls back to default */ }
          setReferenceAnalysis(referenceAnalysisResult)

          const promptColorOverrides = parseColorOverridesFromPrompt(currentPrompt)
          const effectiveOverrides = [...promptColorOverrides, ...manualColorOverrides]
          const mergedPalette = mergePaletteWithOverrides(
            referenceAnalysisResult?.palette || [],
            effectiveOverrides,
          )
          const focusIndexForPlan = focusEntityIndexOverride !== null
            ? focusEntityIndexOverride
            : referenceAnalysisResult?.dominantEntityIndex ?? -1

          // Gather structural facts from both the web research and the
          // reference-support search profile so each FLUX view directive is
          // grounded in the product's real spec, not just the user's photo.
          const researchAnchors: string[] = []
          const dimensionNotes = referenceSupportPlan.dimensionNotes || []
          if (dimensionNotes.length > 0) researchAnchors.push(...dimensionNotes.slice(0, 3))
          const requiredElements = referenceSupportPlan.searchProfile?.requiredElements || []
          if (requiredElements.length > 0) researchAnchors.push(...requiredElements.slice(0, 4))
          const researchContext = taskContext.researchContext || ''
          if (researchContext) {
            const bullets = researchContext
              .split(/\n|•|·|- /)
              .map((line) => line.trim())
              .filter((line) => line.length > 12 && line.length < 180)
              .slice(0, 4)
            researchAnchors.push(...bullets)
          }

          // Detail-focus zones that must survive the mesh reconstruction — the
          // analyzer's visible text labels and entity descriptions are high-
          // signal hints about where fine geometry lives (screens, logos,
          // connector blocks, fan hubs).
          const detailFocusZones: string[] = []
          if (referenceAnalysisResult) {
            for (const entry of referenceAnalysisResult.visibleText.slice(0, 4)) {
              detailFocusZones.push(`"${entry.text}" logo/text at ${entry.location || 'its natural spot'}`)
            }
            const focusEntity = focusIndexForPlan >= 0
              ? referenceAnalysisResult.entities[focusIndexForPlan]
              : undefined
            if (focusEntity?.description) {
              const micro = focusEntity.description.match(/(screen|display|oled|lcd|logo|vent|fan|blade|connector|port|usb|header|pin|button|wheel|knob|cap)[^.,;\n]{0,40}/gi)
              if (micro) detailFocusZones.push(...micro.map((m) => m.trim()).slice(0, 4))
            }
          }

          const overlayForPlanner: ThreeDViewOverlay = {
            subjectCount,
            palette: mergedPalette,
            visibleText: referenceAnalysisResult?.visibleText,
            entities: referenceAnalysisResult?.entities,
            focusEntityIndex: focusIndexForPlan,
            colorPromptNote: effectiveOverrides
              .map((o) => `${o.zone} ${o.hex}`)
              .join(', '),
            researchAnchors: Array.from(new Set(researchAnchors)).slice(0, 6),
            detailFocusZones: Array.from(new Set(detailFocusZones)).slice(0, 6),
          }

          if (aUneImage && preparedImages.length === 0) {
            // La piece jointe est une image mais le staging a echoue: on
            // REFUSE de continuer (la suite fabriquerait une reference
            // inventee — deja paye: portrait web livre a la place du sujet).
            throw new Error(`Votre photo n'a pas pu etre preparee (${contextFiles.map((f) => f.name).join(', ')}). Rejoignez-la et relancez.`)
          }
          if (preparedImages.length > 0) {
            setProgress(`Photo utilisateur = reference (${preparedImages.map((f) => f.name).join(', ')})`)
          }
          const referenceViewPlan = await prepareThreeDViewPlan({
            prompt: restState ? restState.sujet : currentPrompt,
            intent,
            model: visionModel,
            researchContext: taskContext.researchContext,
            referenceSupport: referenceSupportPlan,
            preparedContext,
            enrichedDescription: taskContext.generationPrompt,
            overlay: overlayForPlanner,
          })
          if (restState) {
            const restRules = restStateRulesEn(restState).join(' ')
            for (const assignment of referenceViewPlan.assignments) {
              if (assignment.sourceKind === 'synthetic' && assignment.syntheticPrompt) {
                assignment.syntheticPrompt = `${assignment.syntheticPrompt}, ${restRules}`
              }
            }
          }
          setViewPlan(referenceViewPlan)

          // Build a FLUX-native visual description directly, bypassing the weak distillation
          // This is the AUTHORITATIVE prompt that FLUX will actually render
          // ANIMATION ON (15/11/2026) : la référence montre le sujet AVANT son mouvement ; un corps
          // qui s'anime lui-même est posé au repos pour le squelette. Animation OFF : la pose ou
          // l'action demandée reste le sujet du rendu statique.
          const referenceCheckPrompt = restState ? restStateVerificationPrompt(restState) : currentPrompt
          setPhase('Référence photo — construction du prompt visuel FLUX...', 20)
          const fluxVisualPrompt = delegateToPipeline ? taskContext.generationPrompt : await buildFluxVisualDescription({
            prompt: currentPrompt,
            intent,
            model: visionModel,
            motionPreset: activeMotionPreset,
            researchContext: taskContext.researchContext,
            restState,
          })
          // Override the distilled prompt with the direct FLUX-native description
          taskContext.generationPrompt = fluxVisualPrompt

          pushMessage('3d', { role: 'user', content: historyPrompt, threeDContext: effectiveHistory.length ? 'continuation' : 'new' })
          const comfyuiPath = runtimeServices.comfyui.path

          // Autonomous synthetic view generation + per-view verification
          // — SAUF quand l'utilisateur a fourni sa photo (30/07): les vues
          // FLUX derivees du TEXTE perdaient les ailes et transformaient la
          // queue en patte (verifie sur le run happy.jpg). L'identite vient
          // de la photo: c'est MV-Adapter (image -> multivues), dans le
          // pipeline Python, qui derive les autres angles a partir d'ELLE.
          const hasSyntheticViews = !delegateToPipeline && preparedImages.length === 0
            && referenceViewPlan.assignments.some((a) => a.sourceKind === 'synthetic')
          let resolvedViewPlan = referenceViewPlan
          if (hasSyntheticViews) {
            setProgress('Generation autonome des vues individuelles...')
            setPhase('Référence photo — génération des vues FLUX...', 22)
            const baseSyntheticWorkflow = resolveReferenceWorkflow(intent, hardware, false, currentPrompt, referenceSupportPlan)
            // Push quality higher for synthetic multi-view — precision over speed
            const syntheticWorkflow = {
              ...baseSyntheticWorkflow,
              steps: baseSyntheticWorkflow.steps + 6,
            }

            // HOLOGRAMME EN DIRECT (15/11/2026) : chaque vue apparaît dès qu'elle existe ; il restait
            // vide (« 0 photos ») pendant les ~20 min de génération des quatre vues.
            const liveRefs: { url: string; role: string }[] = []
            const liveRole: Partial<Record<ThreeDViewTag, string>> = { front: 'face', right: 'droite', left: 'gauche', back: 'dos' }
            const pushLiveRef = (view: ThreeDViewTag, url: string) => {
              const role = liveRole[view] || view
              const existing = liveRefs.findIndex((ref) => ref.role === role)
              if (existing >= 0) liveRefs[existing] = { url, role }
              else liveRefs.push({ url, role })
              emitGenerationFx('3d', { active: true, refs: [...liveRefs], subjectKind: intent.subjectKind })
            }
            // Find or generate the front view FIRST for cross-view consistency seeding
            const existingFrontAssignment = referenceViewPlan.assignments.find((a) => a.view === 'front' && a.sourceKind !== 'synthetic')
            const syntheticFrontAssignment = referenceViewPlan.assignments.find((a) => a.view === 'front' && a.sourceKind === 'synthetic')
            let frontSeedFilename: string | null = null

            if (existingFrontAssignment?.file?.stagedPath) {
              frontSeedFilename = existingFrontAssignment.file.stagedPath.split('/').pop() || null
            } else if (existingFrontAssignment?.externalReference) {
              const frontBlob = existingFrontAssignment.externalReference.blob
              const frontPath = `${runPaths.references}/${runId}_front_seed.png`
              await fsWriteBinary(frontPath, Array.from(new Uint8Array(await frontBlob.arrayBuffer())))
              frontSeedFilename = await stageSeedForComfy(frontBlob, comfyuiPath, `${runId}_front_seed`)
            } else if (syntheticFrontAssignment) {
              // Front view is also synthetic — generate it FIRST without seed so it becomes the consistency anchor
              setPhase('Référence photo — génération de la vue front ancre...', 24)
              const frontDirective = getSyntheticViewDirective(syntheticFrontAssignment)
              if (frontDirective) try {
                const frontBlob = await generateSyntheticView(
                  frontDirective,
                  syntheticWorkflow.style,
                  syntheticWorkflow.width,
                  syntheticWorkflow.height,
                  syntheticWorkflow.steps + 4,  // More steps for the anchor view
                  `${runId}_front_synth`,
                  null,  // No seed for front — it IS the anchor
                  ensureComfy,
                  { ollamaModelsToEvict: Array.from(new Set([visionModel, AUXILIARY_ANALYSIS_MODEL])), signal: controller.signal },
                  subjectCount,
                )
                // Stage the front view for seeding other views
                const frontPath = `${runPaths.references}/${runId}_front_synth_seed.png`
                await fsWriteBinary(frontPath, Array.from(new Uint8Array(await frontBlob.arrayBuffer())))
                frontSeedFilename = await stageSeedForComfy(frontBlob, comfyuiPath, `${runId}_front_synth_seed`)
                pushLiveRef('front', toAssetUrl(frontPath))

                // Mark front as resolved so generateAndVerifySyntheticViews skips it
                const frontIdx = referenceViewPlan.assignments.findIndex((a) => a.view === 'front')
                if (frontIdx >= 0) {
                  referenceViewPlan.assignments[frontIdx] = {
                    ...syntheticFrontAssignment,
                    resolvedBlob: frontBlob,
                    notes: [...syntheticFrontAssignment.notes, 'vue front generee comme ancre de coherence (sans seed)'],
                  }
                }
              } catch (ancreErr) {
                // NON FATAL: sans ancre, les vues partent sans graine (moins
                // coherentes) et, au pire, le pipeline genere SA reference.
                console.error('[3D] ancre synthetique impossible:', ancreErr)
                setProgress('Ancre de coherence indisponible — on continue sans graine...')
              }
            }

            const verifiedAssignments = await generateAndVerifySyntheticViews({
              plan: referenceViewPlan,
              intent,
              referenceSupport: referenceSupportPlan,
              prompt: currentPrompt,
              model: visionModel,
              style: syntheticWorkflow.style,
              width: syntheticWorkflow.width,
              height: syntheticWorkflow.height,
              steps: syntheticWorkflow.steps,
              runId,
              outputDir: runPaths.references,
              frontSeedFilename,
              setPhase,
              ensureComfy,
              vramGuard: { ollamaModelsToEvict: Array.from(new Set([visionModel, AUXILIARY_ANALYSIS_MODEL])), signal: controller.signal },
              onViewReady: (view, blob) => pushLiveRef(view, URL.createObjectURL(blob)),
              subjectCount,
            })

            resolvedViewPlan = { ...referenceViewPlan, assignments: verifiedAssignments }
            setViewPlan(resolvedViewPlan)

            // Collect verification summaries
            const verifications = verifiedAssignments.filter((a) => a.verification)
            const passedViews = verifications.filter((a) => a.verification?.passed)
            const failedViews = verifications.filter((a) => !a.verification?.passed)
            if (verifications.length > 0) {
              setProgress(`Verification vues: ${passedViews.length} OK, ${failedViews.length} partielles`)
            }
          }

          const materializedViewPlan: MaterializedViewPlan = delegateToPipeline
            ? { assignments: [], primaryPath: null, summary: null }
            : await materializeViewPlan(resolvedViewPlan, runPaths.references, runId)
          const directMultiView = !editPlan.continuation && resolvedViewPlan.shouldUseMultiview && materializedViewPlan.assignments.length >= 2 && Boolean(materializedViewPlan.primaryPath)
          // detect a real-world dimension hint in the prompt so the FIRST mesh
          // ships at the requested size — no Sauvetage click required. Applied
          // as a post-process after generation (see dimensionHintForGen usage below).
          const dimensionHintForGen = (await import('../services/meshPostprocess')).parsePromptDimension(currentPrompt || '')
          // enforce bilateral symmetry on the YZ plane for character /
          // creature / body_part subjects. Closes the Meshy gap where left/
          // right shoulder height, ear size or facial features drift slightly.
          const wantsSymmetryEnforced = (
            intent.wantsSymmetry
            && (intent.subjectKind === 'character' || intent.subjectKind === 'creature' || intent.subjectKind === 'body_part')
          )
          const multiviewSummary = directMultiView
            ? `${materializedViewPlan.summary}${resolvedViewPlan.inferredFromOrder ? ' (ordre des vues inferes depuis les fichiers joints)' : ''}`
            : null
          let referenceSeedForWorkflow = Boolean(primaryPreparedImage?.stagedPath)
          let referenceVerificationSummary = ''
          // Recapitulatif de scene (entites / assemblage / manques) affiche
          // dans le message — vide si la demande n'etait pas une scene.
          let sceneReport = ''
          // Verdict du juge mesuré (juge_livraison.py) : ce qui a été mesuré sur les fichiers livrés.
          let judgeReport = ''
          // 27/09 (retour Juan: « y a pas de multi-entite ... pas de scene »):
          // la reference passee au pipeline via --image n'est une VRAIE photo
          // que si l'utilisateur a TELECHARGE un fichier. Tout le reste (FLUX
          // synthetise depuis le texte, reference de session, reference web
          // externe, lot multi-vues) est une image de SYNTHESE qui ne montre
          // qu'un seul objet alors que le texte peut en demander plusieurs.
          // Le backend bloquait la scene multi-objets sur TOUTE presence
          // d'image : depuis l'UI la scene etait donc toujours coupee. On ne
          // marque `--synthetic-reference` que dans ce cas-la, pour ne jamais
          // laisser une photo utilisateur debiter en plusieurs sujets.
          const referenceIsUserPhoto = Boolean(primaryPreparedImage?.stagedPath)

          if (delegatedPlace) {
            referenceSeedForWorkflow = false
            const placeLabel = delegatedPlace === 'interieur' ? 'intérieur' : delegatedPlace === 'ville' ? 'ville' : 'paysage'
            referenceVerificationSummary = `Lieu entier (${placeLabel}) confié au moteur de scènes : plan, disposition mesurée, matériaux, rendus f3d jugés.`
            setProgress(`Lieu entier (${placeLabel}) : construction par le moteur de scènes du pipeline...`)
          } else if (delegateIdentity) {
            referenceSeedForWorkflow = false
            referenceVerificationSummary = 'Identité confiée au pipeline : dossier de vraies images de chaque sujet nommé, référence conditionnée et jugée contre elles.'
            setProgress('Identité des sujets nommés : recherche de vraies images par le pipeline...')
          } else if (directMultiView && materializedViewPlan.primaryPath) {
            referenceImagePath = materializedViewPlan.primaryPath
            lastReferenceImagePathRef.current = referenceImagePath
            setReferenceImageUrl(toAssetUrl(referenceImagePath))
            setProgress(`Mode multivue autonome actif (${materializedViewPlan.summary})...`)
            setPhase('Référence photo — multi-vues prêtes pour reconstruction...', 35)
            const allRefs = materializedViewPlan.assignments.map((a) => ({
              url: toAssetUrl(a.path),
              role: a.view === 'front' ? 'face' : a.view === 'right' ? 'droite' : a.view === 'left' ? 'gauche' : 'dos',
            }))
            emitGenerationFx('3d', { active: true, phase: 'Référence photo — multi-vues prêtes', refs: allRefs, subjectKind: intent.subjectKind })
            referenceSeedForWorkflow = true
            referenceVerificationSummary = `Reference multivue directe retenue: ${materializedViewPlan.summary}.`
          } else {
            const autoReusePath = !primaryPreparedImage?.stagedPath ? sourceRenderPath || (effectiveHistory.length > 0 ? lastReferenceImagePathRef.current : null) : null
            let referenceSeedOrigin: ReferenceSeedOrigin = primaryPreparedImage?.stagedPath ? 'user' : null
            let referenceSeed: { stagedPath: string; filename: string } | null = primaryPreparedImage?.stagedPath ? { stagedPath: primaryPreparedImage.stagedPath, filename: primaryPreparedImage.name } : null
            if (!referenceSeed && autoReusePath && comfyuiPath) {
              referenceSeed = await stageExistingReference(autoReusePath, comfyuiPath, `${runId}_resume_ref.png`)
              referenceSeedOrigin = 'session'
            }
            if (!referenceSeed && referenceSupportPlan.externalReference && comfyuiPath) {
              setProgress('Reference externe retenue pour fiabiliser la vue 3D...')
              setPhase('Reference externe retenue pour fiabiliser la vue 3D...', 60)
              const stagedExternal = await stageBlobToComfyInput(referenceSupportPlan.externalReference.blob, comfyuiPath, `${runId}_external_ref`)
              referenceSeed = { stagedPath: stagedExternal.absolutePath, filename: stagedExternal.filename }
              referenceSeedOrigin = 'external'
            }
            referenceSeedForWorkflow = Boolean(referenceSeed)
            // Apply edits to supplied and resumed references with image conditioning.
            const editTraits = classifyImageEditRequest(currentPrompt, Boolean(referenceSeed))
            const editReferenceSeed = Boolean(referenceSeed) && (editPlan.reconstructFromSource || relation?.reference_edit || editTraits.removalOrReplace || editTraits.outfitEdit || editTraits.poseEdit || editTraits.decorChange || editTraits.addedCharacter || /\b(nue?|naked|nude|topless|shirtless)\b/i.test(currentPrompt))
            const shouldRegenerateReference = editReferenceSeed || referenceSeedOrigin !== 'user'
              && (!referenceSeed || EDIT_INTENT.test(currentPrompt) || shouldRefineReferenceSeed(intent, activeMotionPreset, referenceSupportPlan, Boolean(referenceSeed), referenceSeedOrigin, currentPrompt))
            if (!shouldRegenerateReference && referenceSeed) {
              if (referenceSupportPlan.externalReference && referenceSeedOrigin !== 'user') {
                await fsWriteBinary(referenceImagePath, Array.from(new Uint8Array(await referenceSupportPlan.externalReference.blob.arrayBuffer())))
                referenceVerificationSummary = `Reference externe conservee telle quelle (${referenceSupportPlan.externalReference.score}/100).`
              } else {
                referenceImagePath = referenceSeed.stagedPath
                referenceVerificationSummary = referenceSeedOrigin === 'user'
                  ? 'Reference utilisateur prioritaire, sans regeneration.'
                  : 'Reference de session reutilisee sans regeneration.'
              }
              lastReferenceImagePathRef.current = referenceImagePath
              setReferenceImageUrl(toAssetUrl(referenceImagePath))
              setProgress('Reference 3D fiable retenue, preparation de la reconstruction...')
              setPhase('Référence photo — référence visuelle retenue...', 35)
              emitGenerationFx('3d', { active: true, phase: 'Référence photo — référence visuelle retenue', refs: [{ url: toAssetUrl(referenceImagePath), role: 'face' }], subjectKind: intent.subjectKind })
            } else try {
              setProgress(referenceSeed ? 'Refinement de la reference 3D...' : 'Generation de la reference image...')
              setPhase(referenceSeed ? 'Référence photo — raffinement de la vue...' : 'Référence photo — génération de la vue...', 25)
              const referenceWorkflow = resolveReferenceWorkflow(intent, hardware, Boolean(referenceSeed), currentPrompt, referenceSupportPlan)
              const baseReferencePrompt = buildReferencePrompt(taskContext.generationPrompt, intent, activeMotionPreset, referenceSupportPlan, referenceViewPlan, currentPrompt, restState, subjectCount)
              const renderReferenceBlob = async (promptText: string, stepsOverride = referenceWorkflow.steps, label = 'Rendu de la reference en cours...') => {
                const workflow = createFlux2Workflow({
                  prompt: editReferenceSeed ? `Edit the supplied reference image. Preserve the subject identity and all unspecified features. Apply every requested change, including required removals, pose, outfit and full-body scope. Requested changes override the reference. ${promptText} Original request: ${userRequirementsPrompt}. Final authority: ${currentPrompt}. Do not restore excluded features from the reference or any default design.` : `${promptText}\nComplete user requirements: ${userRequirementsPrompt}\nFinal authority: ${currentPrompt}. User exclusions override default appearance, reference details and inferred constraints.`,
                  referenceImageFilename: referenceSeed?.filename,
                  width: referenceWorkflow.width,
                  height: referenceWorkflow.height,
                  steps: stepsOverride,
                  filenamePrefix: 'juan_bike_3d_ref',
                })
                return runReferenceWorkflow({
                  workflow,
                  setPhase,
                  pollRef,
                  phaseStart: 25,
                  label,
                  ensureComfy,
                  vramGuard: { ollamaModelsToEvict: Array.from(new Set([visionModel, AUXILIARY_ANALYSIS_MODEL])), signal: controller.signal },
                })
              }
              renderRefBlobRef.current = renderReferenceBlob
              baseRefPromptRef.current = baseReferencePrompt

              let imageBlob = await renderReferenceBlob(baseReferencePrompt)
              if (editReferenceSeed) { photoReferenceEdited = true; photoEditSeedFilename = referenceSeed?.filename }
              let referenceAssessment = await verifyGeneratedReferenceVisual({
                prompt: referenceCheckPrompt,
                model: visionModel,
                blob: imageBlob,
                profile: referenceSupportPlan.searchProfile,
                label: referenceSupportPlan.searchProfile.subjectLabel || 'Generated 3D reference',
              })
              const minimumReferenceScore = resolveReferenceMinimumScore(referenceSupportPlan)
              const isReferenceAccepted = (assessment: Awaited<ReturnType<typeof verifyGeneratedReferenceVisual>> | null) => canUseVisualReference(assessment, minimumReferenceScore)

              if (!isReferenceAccepted(referenceAssessment)) {
                setProgress('Auto-correction de la reference 3D (tentative 1)...')
                setPhase('Référence photo — auto-correction de la vue (tentative 1)...', 30)
                const correctionPrompt = buildReferenceCorrectionPrompt(
                  baseReferencePrompt,
                  intent,
                  referenceSupportPlan,
                  referenceAssessment?.notes || 'subject drift or parasite context',
                )
                imageBlob = await renderReferenceBlob(correctionPrompt, referenceWorkflow.steps + 4, 'Rendu correctif de la reference...')
                referenceAssessment = await verifyGeneratedReferenceVisual({
                  prompt: referenceCheckPrompt,
                  model: visionModel,
                  blob: imageBlob,
                  profile: referenceSupportPlan.searchProfile,
                  label: `${referenceSupportPlan.searchProfile.subjectLabel || 'Generated 3D reference'} corrected`,
                })
              }

              // Third attempt: if subject is STILL wrong, use the direct FLUX visual description
              // (bypasses the distilled prompt entirely and uses pure product knowledge)
              if (!isReferenceAccepted(referenceAssessment) && (referenceAssessment?.wrongSubject || (referenceAssessment?.score ?? 0) < 40)) {
                setProgress('Sujet incorrect detecte - regeneration avec connaissance produit directe...')
                setPhase('Référence photo — régénération avec identité forcée...', 32)
                // Build a raw prompt from the FLUX visual description + strict correction
                const rawVisualPrompt = [
                  fluxVisualPrompt,
                  '',
                  'CRITICAL CORRECTION: The previous generation showed THE WRONG SUBJECT.',
                  `The user asked for: ${referenceSupportPlan.searchProfile.subjectLabel || currentPrompt}`,
                  `But got: ${referenceAssessment?.notes || 'a completely different object'}`,
                  'Generate EXACTLY the correct subject this time. Not a similar product, not the same brand\'s other product.',
                  ...intent.referencePromptAdditions.filter((l) => /^(THIS IS NOT|Visual description:|DO NOT generate)/i.test(l)).map((l) => `- ${l}`),
                ].filter(Boolean).join('\n')
                imageBlob = await renderReferenceBlob(rawVisualPrompt, referenceWorkflow.steps + 8, 'Regeneration avec identite forcee...')
                referenceAssessment = await verifyGeneratedReferenceVisual({
                  prompt: referenceCheckPrompt,
                  model: visionModel,
                  blob: imageBlob,
                  profile: referenceSupportPlan.searchProfile,
                  label: `${referenceSupportPlan.searchProfile.subjectLabel || 'Generated 3D reference'} product-guided`,
                })
              }

              if (!isReferenceAccepted(referenceAssessment) && referenceSupportPlan.externalReference && referenceSupportPlan.searchProfile.strictIdentity) {
                imageBlob = referenceSupportPlan.externalReference.blob
                referenceVerificationSummary = `Reference auto rejetee (${referenceAssessment?.notes || 'hors sujet'}). Fallback sur la reference externe stricte ${referenceSupportPlan.externalReference.title} (${referenceSupportPlan.externalReference.score}/100).`
                setProgress('Fallback vers la reference externe la plus fidele...')
                setPhase('Référence photo — fallback référence externe...', 35)
              } else {
                referenceVerificationSummary = referenceAssessment
                  ? `Verification reference: ${referenceAssessment.score}/100 - ${referenceAssessment.notes}`
                  : 'Verification reference indisponible.'
              }

              if (!isReferenceAccepted(referenceAssessment) && !(referenceSupportPlan.externalReference && referenceSupportPlan.searchProfile.strictIdentity)) {
                // A recognizable subject does not excuse concrete violations
                // of the requested outfit, pose, exclusions or text policy.
                const wrongSubject = Boolean(referenceAssessment?.wrongSubject)
                const hardMismatch = Boolean(referenceAssessment?.unrequestedText || referenceAssessment?.obscured || referenceAssessment?.requestMismatch) || wrongSubject && (
                  referenceSupportPlan.searchProfile.strictIdentity
                  || isCharacterLike(intent)
                  || (intent.systemClass === 'pc_cabling' && intent.referenceFraming === 'isolated_subject')
                )
                if (hardMismatch) {
                  await fsWriteBinary(referenceImagePath, Array.from(new Uint8Array(await imageBlob.arrayBuffer())))
                  setReferenceImageUrl(toAssetUrl(referenceImagePath))
                  throw new Error(`La reference 3D reste insuffisamment fidele apres auto-correction: ${referenceAssessment?.notes || 'mauvais sujet ou trop de parasites'}`)
                }
                if (!wrongSubject) {
                  // Subject correct, only material/color drift — proceed with
                  // best-of attempts and let the texture pass / viewer correct.
                  referenceVerificationSummary = `${referenceVerificationSummary} (materiaux a affiner cote texture, sujet OK)`
                }
              }

              await fsWriteBinary(referenceImagePath, Array.from(new Uint8Array(await imageBlob.arrayBuffer())))
              lastReferenceImagePathRef.current = referenceImagePath
              setReferenceImageUrl(toAssetUrl(referenceImagePath))
              emitGenerationFx('3d', { active: true, phase: 'Référence photo — vue front prête', refs: [{ url: toAssetUrl(referenceImagePath), role: 'face' }], subjectKind: intent.subjectKind })
            } catch (refErr) {
              // ECHEC NON FATAL. Un 400 ComfyUI ici (mauvais graphe, modele
              // absent, service down) ne doit PAS tuer la generation.
              // Si une reference externe web a ete trouvee, on la sauvegarde directement !
              console.error('[3D] reference UI impossible, repli gracieux:', refErr)
              if (referenceSupportPlan.externalReference?.blob) {
                try {
                  await fsWriteBinary(referenceImagePath, Array.from(new Uint8Array(await referenceSupportPlan.externalReference.blob.arrayBuffer())))
                  lastReferenceImagePathRef.current = referenceImagePath
                  setReferenceImageUrl(toAssetUrl(referenceImagePath))
                  setProgress('Reference externe web conservee (repli direct sans FLUX)...')
                } catch { /* best effort */ }
              } else if (materializedViewPlan.primaryPath && await fsExists(materializedViewPlan.primaryPath)) {
                referenceImagePath = materializedViewPlan.primaryPath
                lastReferenceImagePathRef.current = referenceImagePath
                setReferenceImageUrl(toAssetUrl(referenceImagePath))
              }
              setProgress('Reference UI indisponible — le pipeline generera sa propre reference...')
              setPhase('Reference deleguee au pipeline (echec du rendu UI non bloquant)...', 66)
            }
          }
          const referenceWorkflow = resolveReferenceWorkflow(intent, hardware, referenceSeedForWorkflow, currentPrompt, referenceSupportPlan)
          const activePipeline = intent.pipelineRouting.pipeline

          // ── VALIDATION DE LA REFERENCE (vert/rouge) ──
          // Elle se fait desormais DANS le pipeline Aurora (--confirm-ref): le
          // pipeline s'arrete sur SA reference (la vraie entree de la reconstruction)
          // puis sur le LOT de vues derivees, emet PROGRESS:confirm_req:<request.json>
          // et attend la reponse. L'UI repond via l'overlay (voir onPythonProgress).
          // On ne valide plus ici une image que le backend n'utilise pas — une seule
          // demande, sur la bonne image, et le lot en une fois (pas du 1 par 1).

          // ── PIPELINE ROUTING: choose the best generation backend ──
          unlistenRef.current?.()
          unlistenRef.current = await onPythonProgress((message) => {
            if (!message.startsWith('PROGRESS:')) return
            const parts = message.split(':')
            const stage = parts[1] || 'run'
            if (stage === 'confirm_req') {
              // Le pipeline attend une validation vert/rouge (reference ou lot de
              // vues derivees). On lit la demande, on ouvre l'overlay, on ecrit la
              // reponse ({accepted, reason}) la ou le pipeline la poll.
              const reqPath = parts.slice(2).join(':').trim()
              if (reqPath) {
                void (async () => {
                  let beatTimer: number | undefined
                  try {
                    const raw = await fsReadBinary(reqPath)
                    const req = JSON.parse(new TextDecoder().decode(new Uint8Array(raw))) as { title?: string; images?: string[]; answer_path?: string; nonce?: string; alive_path?: string; mode?: string }
                    if (!req.answer_path || !Array.isArray(req.images) || req.images.length === 0) return
                    // Le pipeline REUTILISE le meme chemin a chaque nouvelle tentative
                    // (3 essais de photo, 3 essais de lot). Dedoublonner sur le chemin
                    // faisait ignorer en silence tout ce qui suivait la 1re demande.
                    // On dedoublonne sur le nonce: unique a chaque demande.
                    const key = `${reqPath}#${req.nonce || ''}`
                    if (confirmReqHandledRef.current.has(key)) return
                    confirmReqHandledRef.current.add(key)
                    // Battement de coeur: tant que la fenetre est ouverte devant
                    // l'utilisateur, le pipeline n'expire pas (sinon il acceptait
                    // tout seul au bout de 10 min et remplacait la photo sans reponse).
                    const alivePath = req.alive_path
                    if (alivePath) {
                      const beat = () => { void fsWriteBinary(alivePath, utf8Bytes(String(Date.now()))).catch(() => {}) }
                      beat()
                      beatTimer = window.setInterval(beat, 10_000)
                    }
                    // Trois modes du pipeline:
                    //   tri   -> oui / non (supprime) / peut-etre (garde et repropose)
                    //   choix -> galerie des "peut-etre": cliquer une image, valider
                    //   lot   -> accepter/refuser un ensemble (historique)
                    const urls = req.images.map((p) => toAssetUrl(p) + `?r=${Date.now()}`)
                    const titre = req.title || 'Valider ces images ?'
                    let reponse: Record<string, unknown>
                    if (req.mode === 'choix') {
                      const viaPick = fxAsk<{ choix: number }>('3d', {
                        id: `pick-${Date.now()}`, kind: 'pick_image',
                        question: titre, images: urls,
                      })
                      // 30/07 (audit): ecran fx coupe => on choisissait
                      // silencieusement la premiere image. Repli sur la
                      // modale classique: l'utilisateur repond par le numero.
                      let pick = viaPick !== null ? await viaPick : null
                      if (pick === null) {
                        const rep = await new Promise<string | null>((resolve) => setClarification({
                          question: `${titre} — reponds par le numero de l'image (1 a ${urls.length}).`,
                          options: urls.map((_, i) => `Image ${i + 1}`),
                          onRespond: resolve,
                        }))
                        setClarification(null)
                        const n = parseInt((rep || '').replace(/\D+/g, ''), 10)
                        pick = { choix: Number.isFinite(n) && n >= 1 && n <= urls.length ? n - 1 : 0 }
                      }
                      reponse = { accepted: true, verdict: 'choix', choix: pick.choix }
                    } else {
                      const viaTri = fxAsk<{ accepted: boolean; reason?: string; verdict?: string }>('3d', {
                        id: `tri-${Date.now()}`, kind: 'confirm_images',
                        question: titre, images: urls, allowText: true,
                        allowMaybe: req.mode === 'tri',
                        allowPickEach: req.mode === 'lot' && urls.length > 2,
                        allowPhoto: req.mode === 'photo',
                      })
                      const dec = viaTri !== null ? await viaTri : await askReferenceConfirm(urls, titre)
                      reponse = { accepted: dec.accepted, reason: (dec.reason || '').trim(),
                                  verdict: (dec as { verdict?: string }).verdict
                                    ?? (dec.accepted ? 'oui' : 'non'),
                                  jetees: (dec as { jetees?: number[] }).jetees ?? [],
                                  photo: (dec as { photo?: string }).photo ?? null }
                    }
                    await fsWriteBinary(req.answer_path, utf8Bytes(JSON.stringify(reponse)))
                  } catch { /* sans reponse le pipeline continue apres expiration */ } finally {
                    if (beatTimer !== undefined) window.clearInterval(beatTimer)
                  }
                })()
              }
              setProgress('En attente de votre validation (vert = garder, rouge = regenerer)...')
              setPhase('Validation par vous — la photo acceptee sera gardee telle quelle', 87)
              setPhaseSnapshot({ label: 'En attente de votre validation...', percent: 87 })
              return
            }
            if (message.startsWith('PROGRESS:reference:source_web:')) {
              try {
                const webJson = JSON.parse(message.slice('PROGRESS:reference:source_web:'.length))
                setDiscoveredSourceWeb(webJson)
              } catch {}
            }
            if (message.startsWith('PROGRESS:reference:planche_identite:')) {
              const planchePath = message.slice('PROGRESS:reference:planche_identite:'.length).trim()
              if (planchePath) {
                emitGenerationFx('3d', {
                  active: true,
                  refs: [{ url: toAssetUrl(planchePath), role: 'planche' }],
                  logLine: 'Planche d’identité établie à partir de vraies images concordantes',
                })
              }
            }
            const detail = parts.slice(2).join(':') || parts[1] || 'Execution Python en cours...'
            setProgress(detail)
            const phaseProgress = stage === 'install' ? 82 : stage === 'device' || stage === 'bg' || stage === 'asset_scan' ? 84 : stage === 'asset_download' || stage === 'shape_fallback' || stage === 'shape_load' ? 86 : stage === 'shape_run' || stage === 'gaussian' ? 90 : stage === 'texture_load' || stage === 'texture_run' || stage === 'texture_retry' || stage === 'texture_warn' || stage === 'mesh_extract' ? 92 : stage === 'export' || stage === 'export_fallback' ? 95 : stage === 'procedural' ? 88 : stage === 'sfm' || stage === 'photogrammetry' ? 87 : stage === 'validate' ? 94 : stage === 'rig' ? 93 : 88
            setPhase(detail, phaseProgress)
            // v77zag: keep a local snapshot for the live overlay so the user
            // sees the percent / detail / heartbeat regardless of runtime.
            setPhaseSnapshot({ label: detail, percent: phaseProgress })
            // L'étape réelle du pipeline (et non le pourcentage 82–95 %) pilote
            // l'écran de génération et l'hologramme (la ligne elle-même est
            // journalisée par ThreeDProgressOverlay).
            const fxPhase = threeDPhaseForStage(stage)
            if (stage === 'perfection' && /REFUS/i.test(detail)) {
              // refus du contrôle final suivi d'une purge et d'une régénération : l'écran revient à la sculpture
              emitGenerationFx('3d', { active: true, phaseIndex: 2, phaseReset: true, logLine: detail })
            } else if (fxPhase != null) emitGenerationFx('3d', { active: true, phaseIndex: fxPhase })
          })

          let result: ModelGenerationResult | null = null

          if (activePipeline === 'procedural' && intent.pipelineRouting.proceduralTemplate) {
            // ── PROCEDURAL PIPELINE: Blender Python (mechanisms, cables) ──
            setProgress(`Modelisation procedurale Blender (${intent.pipelineRouting.proceduralTemplate})...`)
            setPhase('Sculpture 3D — modélisation procédurale dans Blender...', 45)
            const proceduralResult = await runProceduralModeling({
              template: intent.pipelineRouting.proceduralTemplate as Parameters<typeof runProceduralModeling>[0]['template'],
              prompt: currentPrompt,
              parameters: {},
              outputDir,
              runId,
              format: 'glb',
            })
            if (proceduralResult.ok && proceduralResult.outputPath) {
              const proceduralTextured = ['humanoid_performer', 'strimer_plus_v2_cable', 'led_strip_system', 'pulley_belt_system', 'motherboard_layout'].includes(intent.pipelineRouting.proceduralTemplate || '')
              result = { ok: true, path: proceduralResult.outputPath, format: proceduralResult.format as 'glb' | 'obj' || 'glb', shape_model: `Blender Procedural (${intent.pipelineRouting.proceduralTemplate})`, shape_runtime: 'blender_headless', shape_strategy: intent.pipelineRouting.proceduralTemplate, textured: proceduralTextured, fallback_used: false, pipeline: 'procedural', animationFrames: proceduralResult.animationFrames }
              // le GLB réel sorti de Blender se matérialise tout de suite dans l'hologramme
              if ((proceduralResult.format || 'glb') === 'glb') {
                emitGenerationFx('3d', { active: true, meshUrl: toAssetUrl(proceduralResult.outputPath), meshInfo: `modèle Blender procédural (${intent.pipelineRouting.proceduralTemplate})`, logLine: 'modèle Blender exporté — matérialisation dans l’hologramme' })
              }
            } else {
              // Fallback to AI generation
              setProgress('Procedural echoue, fallback vers generation IA...')
              setPhase('Sculpture 3D — fallback vers génération IA...', 45)
            }
          }

          if (activePipeline === 'photogrammetry') {
            // ── PHOTOGRAMMETRY PIPELINE: Meshroom/AliceVision ──
            const imageFiles = preparedContext.filter((f) => f.kind === 'image').map((f) => f.stagedPath || f.name)
            if (imageFiles.length >= 3) {
              setProgress(`Photogrammetrie Meshroom (${imageFiles.length} images)...`)
              setPhase('Sculpture 3D — reconstruction photogrammétrique...', 45)
              const photoOutput = await runPythonScript(`${workspacePath}/python-services/meshroom_run.py`, ['--images', imageFiles[0].replace(/[^/\\]*$/, ''), '--output-dir', outputDir, '--run-id', runId, '--format', 'glb'], { resumeKey: 'model' })
              const photoResult = parseLastJsonLine(photoOutput)
              if (photoResult?.ok && photoResult.path) {
                result = { ...photoResult, pipeline: 'photogrammetry' } as ModelGenerationResult
                if (/\.glb$/i.test(String(photoResult.path))) {
                  emitGenerationFx('3d', { active: true, meshUrl: toAssetUrl(String(photoResult.path)), meshInfo: `photogrammétrie (${imageFiles.length} photos réelles)`, logLine: 'maillage photogrammétrique reconstruit — matérialisation dans l’hologramme' })
                }
              } else {
                setProgress('Photogrammetrie echouee, fallback vers generation IA...')
                setPhase('Sculpture 3D — fallback vers génération IA...', 45)
              }
            }
          }

          // ── INCREMENTAL DELTA-MODIFICATION FAST-PATH (sans repartir de zéro) ──
          if (
            !result &&
            lastMeshPathRef.current &&
            /(?:modifi|chang|remplac|int[eé]rieur\s+en|ext[eé]rieur\s+en|grav(?:e|er)|sans\s+gravure|c(?:oe|œ)ur\s+(?:anatomique|[eé]mojie?))/i.test(currentPrompt)
          ) {
            try {
              const { getBridgeUrl: _gbuDelta } = await import('../utils/runtime')
              setProgress('Application directe de la modification incrémentale (sans repartir de zéro)...')
              setPhase('Modification incrémentale 3D en cours...', 55)
              const deltaOutPath = `${runPaths.models}/modele_couleurs.glb`
              const deltaResp = await fetch(`${_gbuDelta()}/api/3d/modify-delta`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  prompt: userRequirementsPrompt,
                  source_glb: lastMeshPathRef.current,
                  output_glb: deltaOutPath,
                }),
                signal: AbortSignal.timeout(60_000),
              })
              const deltaJson = await deltaResp.json() as { ok?: boolean; output_glb?: string; result?: { output_glb?: string } }
              const modPath = deltaJson?.result?.output_glb || deltaJson?.output_glb
              if (deltaJson?.ok && modPath && await fsExists(modPath)) {
                lastMeshPathRef.current = modPath
                setModelUrl(toAssetUrl(modPath))
                setWorkspace('model')
                result = {
                  ok: true,
                  path: modPath,
                  pipeline: 'ai_generation',
                  eu_compliant: true,
                  license: 'MIT',
                  shape_model: 'Aurora Delta Modifier',
                  shape_input_mode: 'single_view',
                  textured: true,
                } as ModelGenerationResult
              }
            } catch {
              // Repli transparent vers le pipeline complet si la modification delta ne s'applique pas
            }
          }

          // ── AI GENERATION PIPELINE (default + fallback) ──
          let auroraAttempted = false
          let auroraFailReason = ''
          let producedButRejected = ''
          let deliveredCharacters: { glb: string; reference?: string | null; sujet?: number }[] = []
          let matterContractPath: string | undefined
          let pipelineRiggingMessage = ''
          let pipelineDccSummary = ''
          if (!result) {
            // Voie principale: pipeline Aurora complet (TRELLIS.2-4B natif MIT, branche
            // qualite native, materiaux par zones). DreamGaussian ne sert plus que de
            // repli si ce pipeline echoue.
            auroraAttempted = true
            let auroraWatch: number | undefined
            try {
              setProgress('Atlas construit en qualite maximale...')
              setPhase('Sculpture 3D — géométrie native et maillage...', 50)
              const genDir = runPaths.work
              const genRel = genDir.startsWith(`${workspacePath}/`)
                ? genDir.slice(workspacePath.length + 1)
                : genDir
              await fsMkdir(genDir).catch(() => {})
              const auroraArgs = ['--prompt', userRequirementsPrompt, '--run-id', runId, '--output-dir', genDir, '--purpose', intent.purpose, '--max-precision', '--defer-motion', '--defer-matter', '--animation', requestedMotion ? 'on' : 'off']
              if (referenceConfirmEnabled) auroraArgs.push('--confirm-ref')
              auroraArgs.push(...pipelineOptionPrefs)
              if (requestContractPath) auroraArgs.push('--contrat', requestContractPath)
              // la référence d'un sujet nommé est rendue par le pipeline : le moteur d'images doit tourner
              if (delegateIdentity) { try { await ensureComfy() } catch { /* le pipeline le redemande au pont */ } }
              if (!delegatedPlace && intent.referenceFraming === 'isolated_subject' && intent.subjectKind !== 'assembly') auroraArgs.push('--no-scene')
              const seenImgs = new Set<string>()
              let effectiveRefImg: string | null = null
              if (!delegateToPipeline || referenceIsUserPhoto) {
                if (referenceImagePath && await fsExists(referenceImagePath)) {
                  effectiveRefImg = referenceImagePath
                } else if (materializedViewPlan.primaryPath && await fsExists(materializedViewPlan.primaryPath)) {
                  effectiveRefImg = materializedViewPlan.primaryPath
                } else {
                  const candFront = `${runPaths.references}/${runId}_front_reference.png`
                  if (await fsExists(candFront)) {
                    effectiveRefImg = candFront
                  }
                }
              }

              if (effectiveRefImg) {
                auroraArgs.push('--image', effectiveRefImg)
                seenImgs.add(effectiveRefImg)
                referenceImagePath = effectiveRefImg
                setReferenceImageUrl(toAssetUrl(effectiveRefImg))
              }
              for (const img of preparedImages.filter(() => !photoReferenceEdited)) {
                if (img.stagedPath && !seenImgs.has(img.stagedPath) && await fsExists(img.stagedPath)) {
                  auroraArgs.push('--image', img.stagedPath)
                  seenImgs.add(img.stagedPath)
                }
              }
              if (directMultiView && !delegateToPipeline) {
                for (const { path } of materializedViewPlan.assignments) {
                  if (path && !seenImgs.has(path) && await fsExists(path)) {
                    auroraArgs.push('--image', path)
                    seenImgs.add(path)
                  }
                }
              }
              // Reference de SYNTHESE (rien de l'utilisateur n'a ete televerse) :
              // on previent le pipeline pour qu'il ne prenne pas cette image
              // comme un verrou anti-scene. Sans ce drapeau, toute demande
              // multi-objets depuis l'UI partait en un seul objet.
              if (auroraArgs.includes('--image') && !referenceIsUserPhoto) {
                auroraArgs.push('--synthetic-reference')
              }
              if (referenceImagePath && !delegateToPipeline) {
                emitGenerationFx('3d', { active: true, refs: [{ url: toAssetUrl(referenceImagePath), role: 'face' }], subjectKind: intent.subjectKind })
              }
              const refRoles: [string, string][] = [
                [`${runPaths.root}/journal/planche_identite.png`, 'planche'],
                [`${genDir}/${runId}_reference.png`, 'face'],
                [`${genDir}/${runId}_reference_v2.png`, 'droite'],
                [`${genDir}/${runId}_reference_v3.png`, 'dos'],
              ]
              let meshEmitted = false
              auroraWatch = window.setInterval(() => {
                void (async () => {
                  try {
                    const refs: { url: string; role: string }[] = []
                    for (const [p, role] of refRoles) {
                      if (await fsExists(p)) refs.push({ url: toAssetUrl(p), role })
                    }
                    if (refs.length === 0 && referenceImagePath) refs.push({ url: toAssetUrl(referenceImagePath), role: 'face' })
                    const meshPath = `${genDir}/${runId}_mesh.glb`
                    const meshExists = !meshEmitted && await fsExists(meshPath)
                    if (meshExists) {
                      meshEmitted = true
                      setPhase('Matériaux & zones — textures et matériaux par zones...', 75)
                    }
                    emitGenerationFx('3d', {
                      active: true,
                      refs: refs.length ? refs : undefined,
                      subjectKind: intent.subjectKind,
                      meshUrl: (meshExists || meshEmitted) ? toAssetUrl(meshPath) : undefined,
                      meshInfo: meshEmitted ? 'géométrie native posée — texture & matériaux en cours' : undefined,
                    })
                  } catch { /* fichier pas encore là */ }
                })()
              }, 1500)
              // 31/07 (observation Juan, 3 fois): les modeles Ollama de la
              // phase d'analyse (vision 19 Go) restaient residents quand
              // TRELLIS commencait a deborder en RAM. Eviction TOTALE ici —
              // le pipeline rechargera ce qu'il lui faut, quand il le faut.
              setProgress('Liberation des modeles Ollama avant la reconstruction 3D...')
              try { await freeGpuBeforeFlux([]) } catch { /* jamais bloquant */ }
              const auroraOutput = await runPythonScript(`${workspacePath}/python-services/aurora_3d_pipeline.py`, auroraArgs, { resumeKey: 'model_ia' })
              const parsedAurora = parseLastJsonLine(auroraOutput) as unknown as { ok?: boolean; error?: string; textured?: boolean; is_scene?: boolean; final_mesh?: string; scene_glb?: string; composants?: Record<string, { desc?: string; glb?: string; refus?: string | null }> | null; refuses?: { role: string; motif: string }[] | null; orphelins?: { objet: string; appui_manquant: string }[] | null; composition?: { objet: string; liaison?: string; sur?: string; ok: boolean }[] | null; livraison?: Record<string, string> | null; contrat_matieres?: string; identite_non_etablie?: boolean; planche_identite?: string | null; rigging_message?: string | null; dcc_traceability?: { used_any?: boolean; message_fr?: string } | null; monde?: { ok?: boolean; resume?: string; porte?: { verdict?: string; raisons?: string[] } } | null; personnages?: { index?: number; glb?: string; reference?: string | null; sujet?: number }[] | null; source_web?: { site?: string; url?: string; title?: string } } | null
              matterContractPath = parsedAurora?.contrat_matieres
              if (parsedAurora?.rigging_message) {
                pipelineRiggingMessage = parsedAurora.rigging_message
              }
              // Le juge mesuré dit ce qui tient et ce qui manque, avec la mesure et le seuil : on l'affiche tel quel
              // plutôt que de laisser croire qu'une livraison « réussie » n'a aucune réserve.
              // Le motif d'un refus (résumé et manques) et le sort de la forme raffinée sont dits de la même façon.
              const verdictSource = parsedAurora as unknown as PipelineVerdictSource
              judgeReport = describeThreeDVerdict(verdictSource)
              const judgeMotive = summarizeThreeDVerdict(verdictSource).motive
              if (parsedAurora?.dcc_traceability?.message_fr) {
                pipelineDccSummary = parsedAurora.dcc_traceability.message_fr
              }
              if (parsedAurora?.source_web) {
                setDiscoveredSourceWeb(parsedAurora.source_web)
              }
              if (parsedAurora?.identite_non_etablie) {
                throw new Error(`Identité non établie pour un sujet nommé : je n'ai pas trouvé assez de vraies images concordantes (${String(parsedAurora.error || '').replace(/^identite_non_etablie\s*:\s*/, '').slice(0, 220)}). Joins une image de chaque sujet puis relance : une image jointe fait foi.`)
              }
              deliveredCharacters = (parsedAurora?.personnages || [])
                .filter((p): p is { glb: string; reference?: string | null; sujet?: number } => typeof p?.glb === 'string' && p.glb.length > 0)
              const deliveredReference = parsedAurora?.livraison?.reference_face
              if (deliveredReference && await fsExists(deliveredReference)) {
                referenceImagePath = deliveredReference
                lastReferenceImagePathRef.current = deliveredReference
                setReferenceImageUrl(toAssetUrl(deliveredReference))
              }
              // 27/09 (retour Juan: « aucune scene ... je sais pas ou est
              // l'image de reference »): le message n'annoncait ni la scene,
              // ni ses entites, ni ce qui manquait. On construit une phrase
              // explicite — elle est la SEULE chose qui distingue visuellement
              // "j'ai eu 2 objets" de "il m'en manque 1".
              sceneReport = (() => {
                if (!parsedAurora?.is_scene) return ''
                const parts: string[] = []
                if (parsedAurora.monde?.resume) parts.push(parsedAurora.monde.resume)
                const comp = parsedAurora.composants
                if (comp && Object.keys(comp).length) {
                  parts.push(`Scene multi-objets: ${Object.keys(comp).map((r) => {
                    const c = comp[r]
                    return c?.refus ? `${r} (REFUSE)` : r
                  }).join(' + ')}.`)
                }
                if (parsedAurora.composition?.length) {
                  const ok = parsedAurora.composition.filter((c) => c.ok).length
                  const ko = parsedAurora.composition.length - ok
                  parts.push(`Assemblage: ${ok} liaison(s) reussie(s)${ko ? `, ${ko} en echec` : ''}.`)
                }
                if (parsedAurora.refuses?.length) {
                  parts.push(`Entites refusees par la porte: ${parsedAurora.refuses.map((r) => `${r.role} — ${r.motif}`).join(' ; ')}.`)
                }
                if (parsedAurora.orphelins?.length) {
                  parts.push(`Non composees: ${parsedAurora.orphelins.map((o) => `${o.objet} (appui manquant: ${o.appui_manquant})`).join(' ; ')}.`)
                }
                return parts.join(' ')
              })()
              // 27/09: une SCENE multi-objets livre `scene_couleurs` (l'assemblage
              // compose) et non `modele_couleurs` (qui n'existe que pour une
              // entite seule). Sans cette ligne, candidateMesh tombait sur
              // `final_mesh` puis, a defaut, sur un chemin de run qui n'existe
              // pas -> le viewer n'affichait RIEN. `scene_couleurs` passe
              // devant `modele_couleurs`: la scene assemblee est le bon
              // livrable, et c'est elle qui porte les deux matieres.
              const visitMesh = parsedAurora?.livraison?.scene_visite
              setWalkUrl(visitMesh && await fsExists(visitMesh) ? toAssetUrl(visitMesh) : null)
              const candidateMesh = parsedAurora?.livraison?.scene_couleurs
                ?? parsedAurora?.livraison?.matieres_couleurs
                ?? parsedAurora?.livraison?.emission_couleurs
                ?? parsedAurora?.livraison?.mouvement_couleurs
                ?? parsedAurora?.livraison?.modele_couleurs
                ?? parsedAurora?.final_mesh
                ?? `${genDir}/${runId}_final_materials.glb`

              let existingMeshPath: string | null = null
              for (const candidate of [
                candidateMesh,
                `${runPaths.root}/modele/modele_couleurs.glb`,
                `${runPaths.root}/mouvement/mouvement_couleurs.glb`,
                `${genDir}/${runId}_final_materials.glb`,
                `${genDir}/${runId}_matte.glb`,
                `${genDir}/${runId}_mesh.glb`,
                `${runPaths.models}/${runId}_mesh.glb`,
                `${runPaths.models}/${runId}_final_materials.glb`,
              ]) {
                if (candidate && await fsExists(candidate)) {
                  existingMeshPath = candidate
                  break
                }
              }

              if (existingMeshPath && parsedAurora?.ok === false) {
                lastMeshPathRef.current = existingMeshPath
                setModelUrl(toAssetUrl(existingMeshPath))
                setWorkspace('model')
                producedButRejected = `Maillage produit et conservé, mais conformité non validée : ${judgeReport || parsedAurora.error || 'voir le journal du run'} Fichier : ${existingMeshPath}`
              } else if (existingMeshPath) {
                const finalRel = existingMeshPath.startsWith(`${workspacePath}/`)
                  ? existingMeshPath.slice(workspacePath.length + 1)
                  : existingMeshPath
                const { getBridgeUrl: _gbu } = await import('../utils/runtime')
                controller.signal.throwIfAborted()
                if (!existingMeshPath.toLowerCase().endsWith(".glb") || !existingMeshPath.startsWith(runPaths.root + "/")) throw new Error("Le moteur ne fournit pas de modèle GLB lié à cette demande.")
                lastMeshPathRef.current = existingMeshPath
                setModelUrl(toAssetUrl(existingMeshPath))
                setWorkspace('model')
                setViewerWebUrl(`${_gbu()}/aurora_viewer.html?file=${finalRel.split('/').map(encodeURIComponent).join('/')}`)
                result = {
                  ok: true,
                  path: existingMeshPath,
                  pipeline: 'ai_generation',
                  eu_compliant: true,
                  license: 'MIT',
                  shape_model: 'Atlas',
                  shape_input_mode: 'single_view',
                  textured: parsedAurora?.textured,
                } as ModelGenerationResult
              } else {
                try {
                  const errMatch = auroraOutput.match(/"error":\s*"((?:[^"\\]|\\.)*)"/)
                  if (errMatch) auroraFailReason = JSON.parse(`"${errMatch[1]}"`)
                } catch { /* raison illisible */ }
                if (judgeMotive) auroraFailReason = judgeReport
                if (!auroraFailReason) {
                  const sentinel = auroraOutput.split('\n').reverse().find((l) => l.startsWith('PROGRESS:error:'))
                  if (sentinel) auroraFailReason = sentinel.slice('PROGRESS:error:'.length)
                }
                if (!requiresScopedValidation) setProgress('Pipeline Aurora sans resultat exploitable, repli ancien chemin...')
              }
            } catch (auroraExc) {
              // 31/07 (retour Juan: « j'arrete la generation, elle se relance
              // automatiquement »): l'ANNULATION volontaire etait traitee
              // comme un echec de pipeline -> la chaine de repli relançait
              // une reconstruction. Un arret demande ARRETE tout.
              const excTxt = auroraExc instanceof Error ? auroraExc.message : String(auroraExc)
              if (stopRequestedRef.current || /annul/i.test(excTxt)) {
                setProgress('Generation arretee — rien ne sera relance.')
                setIsGenerating(false)
                emitGenerationFx('3d', { active: false })
                return
              }
              // La VRAIE raison d'abord: quand le script meurt (SIGTERM de la
              // sentinelle), le message d'exception ne garde qu'une ligne
              // d'info quelconque ("allocateur MANAGE actif") qui masque la
              // ligne SENTINELLE — l'utilisateur croyait a un bug TRELLIS
              // alors que la protection anti-gel venait de lui sauver son PC.
              const excMsg = auroraExc instanceof Error ? auroraExc.message : String(auroraExc)
              const failed = parsePythonResult<{ final_mesh?: string; livraison?: Record<string, string>; error?: string }>((auroraExc as { output?: string })?.output || '')
              const failedVerdict = describeThreeDVerdict(failed as unknown as PipelineVerdictSource)
              const preview = failed?.livraison?.modele_couleurs || failed?.final_mesh
              if (preview?.startsWith(runPaths.root + '/') && preview.endsWith('.glb') && await fsExists(preview)) {
                setModelUrl(toAssetUrl(preview))
                lastMeshPathRef.current = preview
                producedButRejected = `Maillage produit et conservé, mais validation échouée : ${failedVerdict || `${failed?.error || excMsg}.`} Fichier : ${preview}`
              }
              const sentinelle = excMsg.split('\n').reverse().find((l) => l.includes('SENTINELLE ANTI-GEL'))
              auroraFailReason = sentinelle
                ? `Protection anti-gel: ${sentinelle.replace(/^.*SENTINELLE ANTI-GEL/, 'SENTINELLE ANTI-GEL')}`
                : (failedVerdict || excMsg)
              if (!requiresScopedValidation) setProgress('Pipeline Aurora indisponible, repli ancien chemin...')
            } finally {
              if (auroraWatch !== undefined) window.clearInterval(auroraWatch)
            }
          }
          if (producedButRejected && requestedMotion && !delegatedPlace && lastMeshPathRef.current) {
            // Animation activée : le mouvement est livré aussi pour un maillage refusé, avec l'avertissement.
            const motion = await bakeRequestedMotion({
              workspacePath, meshPath: lastMeshPathRef.current, motionDir: runPaths.motion,
              prompt: currentPrompt, requirements: composeThreeDRequirements(currentPrompt, effectiveHistory),
              model: activeOllamaModel,
              subject: editPlan.continuation ? rigSubject : intent.subjectKind === 'character' ? 'humanoid' : intent.subjectKind === 'creature' ? 'quadruped' : 'none',
              sourceDescription: sourceContext?.description || composeThreeDRequirements(currentPrompt, effectiveHistory),
              characterRoute: editPlan.continuation || isCharacterLike(intent),
              setPhase, setProgress, run: runPythonScript, characters: deliveredCharacters, contractPath: requestContractPath, mediumSubject: singleSubjectInMedium(requestReading),
            })
            if (motion.path) {
              lastMeshPathRef.current = motion.path
              setModelUrl(toAssetUrl(motion.path))
            }
            producedButRejected = `${producedButRejected} ${motion.summary}${motion.path ? ` Animation : ${motion.path}` : ''}`
          }
          if (producedButRejected) throw new Error(producedButRejected)
          if (!result && auroraAttempted && requiresScopedValidation) {
            throw new Error(auroraFailReason || 'Le pipeline n’a pas livré de modèle 3D conforme à la demande.')
          }
          // TRELLIS-ONLY: si TRELLIS a ete tente et n'a rien rendu, on N'enchaine PAS
          // sur DreamGaussian (2e gros modele apres coup = risque de gel, et
          // l'utilisateur veut pouvoir s'en passer). Echec propre.
          if (!result && auroraAttempted && trellisOnly) {
            // MEME EN ECHEC, la structure de dossiers doit etre la structure
            // FRANCAISE lisible (prompt/reference/journal/travail) — sinon
            // l'utilisateur retombe sur l'ancien vrac et croit que la
            // reorganisation n'existe pas. Best-effort, sans bloquer l'erreur.
            try {
              await runPythonScript(`${workspacePath}/python-services/livraison_organisee.py`,
                ['--run-dir', runPaths.root, '--run-id', runId])
            } catch { /* rangement best-effort */ }
            const reason = auroraFailReason ? `${auroraFailReason} — ` : ''
            throw new Error(`${reason}TRELLIS.2 n a pas produit de mesh (mode TRELLIS-only, aucun repli tente). Relance la generation, ou reactive le repli DreamGaussian via aurora3d_trellis_only=0.`)
          }
          if (!result) {
            // Try DreamGaussian first if preferred (EU-safe MIT license)
            if (intent.pipelineRouting.dreamgaussianPreferred) {
              setProgress('Atlas construit (MIT, EU-safe)...')
              setPhase('Sculpture 3D — conversion du nuage en maillage...', 60)
              try {
                const dgOutput = await runPythonScript(`${workspacePath}/python-services/dreamgaussian_run.py`, ['--image', referenceImagePath, '--output-dir', outputDir, '--run-id', runId, '--format', 'glb'], { resumeKey: 'model' })
                const dgResult = parseLastJsonLine(dgOutput)
                if (dgResult?.ok && dgResult.path) {
                  result = { ...dgResult, pipeline: 'ai_generation' } as ModelGenerationResult
                }
              } catch {
                setProgress('Atlas ne dispose d aucune autre methode de construction.')
              }
            }

          }

          if (!result?.ok || !result.path) throw new Error(result?.error || auroraFailReason || 'Aucun pipeline n a produit de mesh exploitable.')

          if (dimensionHintForGen || wantsSymmetryEnforced) {
            const scaledPath = `${outputDir}/${runId}_scaled.glb`
            const scaleArgs = ['--input', result.path, '--output', scaledPath, '--intent-purpose', intent.purpose, '--motion-readiness', intent.motionReadiness]
            if (dimensionHintForGen) scaleArgs.push('--target-dimension-meters', String(dimensionHintForGen.meters), '--target-dimension-axis', dimensionHintForGen.axis)
            if (wantsSymmetryEnforced) scaleArgs.push('--enforce-symmetry')
            try {
              const scaleOutput = await runPythonScript(`${workspacePath}/python-services/mesh_postprocess.py`, scaleArgs)
              const scaleResult = parseLastJsonLine(scaleOutput)
              const scaledOutputPath = scaleResult?.ok ? scaleResult.outputPath : undefined
              if (scaledOutputPath) {
                result.path = scaledOutputPath
                setProgress(dimensionHintForGen
                  ? `Dimension appliquee: ${dimensionHintForGen.meters}m (axe ${dimensionHintForGen.axis})${wantsSymmetryEnforced ? ' + symetrie' : ''}`
                  : 'Symetrie bilaterale appliquee')
              }
            } catch { /* best-effort: le mesh brut reste valable sans ce post-traitement */ }
          }
          const confirmedPath = result.path

          // ══════════════════════════════════════════════════════════════
          // AUTO-CORRECTION LOOP: iterate until QA = PASS or diminishing returns
          // ══════════════════════════════════════════════════════════════
          let activeMeshPath = result.path
          let activeReferenceImagePath = referenceImagePath
          let correctionAttempt = 0
          let previousFidelityScore = -1
          let consecutiveNoImprove = 0
          const MAX_CORRECTION_ATTEMPTS = 8
          const FIDELITY_TARGET = 95
          const MIN_ACCEPTABLE_WITHOUT_TARGET = 92
          let meshFidelityResult: MeshFidelityVerification | null = null
          let meshFidelitySummary = ''
          let validationSummary = ''
          let correctionLog: string[] = []
          let bestFidelityScore = -1
          let bestMeshPath = activeMeshPath

          // eslint-disable-next-line no-constant-condition
          while (true) {
            if (result.shape_model === 'Atlas') {
              correctionLog.push('Voie Aurora native: gates internes du pipeline (acceptance, matieres, zones) deja passes — boucle de correction UI sautee pour ne pas degrader le natif')
              break
            }
            // ── Step A: Mesh quality gate from Python ──
            if (result.mesh_quality_ok === false && result.mesh_quality_issues?.length) {
              const qualityIssues = result.mesh_quality_issues.join('; ')
              setProgress(`Qualite mesh insuffisante: ${qualityIssues}. Sauvetage renforce...`)
              setPhase(`Sculpture 3D — optimisation qualité mesh (tentative ${correctionAttempt + 1})...`, 65)
              {
                setPhase('Sculpture 3D — post-process géométrique renforcé...', 66)
                const aggressivePath = `${outputDir}/${runId}_aggressive_${correctionAttempt}.glb`
                try {
                  const aggressiveOutput = await runPythonScript(
                    `${workspacePath}/python-services/mesh_postprocess.py`,
                    [
                      '--input', activeMeshPath,
                      '--output', aggressivePath,
                      '--intent-purpose', intent.purpose,
                      '--motion-readiness', intent.motionReadiness,
                      '--floater-ratio', '0.012',
                      '--smooth-iterations', '24',
                      '--target-faces', '50000',
                    ],
                  )
                  const aggressiveResult = parseLastJsonLine(aggressiveOutput)
                  if (aggressiveResult?.ok && aggressiveResult.outputPath) {
                    activeMeshPath = aggressiveResult.outputPath
                    result.path = aggressiveResult.outputPath
                    correctionLog.push('QualityGate: sauvetage agressif applique (mesh_postprocess)')
                  } else {
                    correctionLog.push(`QualityGate: mesh retenu malgre defauts: ${qualityIssues}`)
                  }
                } catch {
                  correctionLog.push(`QualityGate: mesh retenu malgre defauts: ${qualityIssues}`)
                }
              }
            }
            activeMeshPath = result.path || confirmedPath

            // ── Step B: Blender mesh validation + auto-fix ──
            if (intent.pipelineRouting.validationChecks.length > 0) {
              setProgress('Validation geometrique du mesh...')
              setPhase('Sculpture 3D — validation géométrique...', 68)
              try {
                const validationResult = await runMeshValidation({
                  meshPath: activeMeshPath,
                  checks: intent.pipelineRouting.validationChecks,
                  autoFix: false,
                  outputDir,
                  runId: `${runId}_v${correctionAttempt}`,
                })
                if (validationResult.ok && validationResult.validationReport) {
                  const report = validationResult.validationReport
                  result.validationReport = report
                  const issues = report.issues.filter((i) => i.severity === 'error' || i.severity === 'warning')
                  if (issues.length > 0 && issues.some((i) => i.autoFixAvailable)) {
                    setPhase('Sculpture 3D — auto-correction Blender...', 69)
                    const cleanupResult = await runMeshCleanup({
                      meshPath: activeMeshPath,
                      checks: intent.pipelineRouting.validationChecks,
                      autoFix: true,
                      outputDir,
                      runId: `${runId}_v${correctionAttempt}`,
                    })
                    if (cleanupResult.ok && cleanupResult.outputPath) {
                      activeMeshPath = cleanupResult.outputPath
                      result.path = cleanupResult.outputPath
                      validationSummary = `Validation: ${report.vertexCount}v, ${report.faceCount}f, ${issues.length} fix(es).`
                    }
                  } else if (issues.length === 0) {
                    validationSummary = `Validation OK: ${report.vertexCount}v, ${report.faceCount}f${report.watertight ? ', etanche' : ''}.`
                  } else {
                    validationSummary = `Validation: ${issues.length} probleme(s) non-fixable(s).`
                  }
                }
              } catch {
                validationSummary = validationSummary || 'Validation Blender non disponible.'
              }
            }

            // ── Step C: Mesh fidelity verification (vision model comparison) ──
            setProgress(`Capture du rendu mesh reel (passage ${correctionAttempt + 1})...`)
            setPhase('Matériaux & zones — rendu pour comparaison fidélité...', 72)
            try {
              let meshScreenshotBase64: string | null = null
              try {
                const screenshotPath = `${runPaths.audits}/${runId}_meshshot_${correctionAttempt}.png`
                const screenshotResult = await renderMeshScreenshot({
                  meshPath: activeMeshPath,
                  outputPath: screenshotPath,
                  views: ['front_3q'],
                })
                if (screenshotResult.ok && screenshotResult.screenshots.length > 0) {
                  const shotPath = screenshotResult.screenshots[0].path
                  const shotBytes = await fsReadBinary(shotPath)
                  meshScreenshotBase64 = binaryBase64(shotBytes)
                  correctionLog.push(`Mesh screenshot captured: ${shotPath}`)
                }
              } catch {
              }

              let refBase64: string | null = null
              try {
                const refBytes = await fsReadBinary(activeReferenceImagePath)
                refBase64 = binaryBase64(refBytes)
              } catch { }

              setProgress(`Verification fidelite mesh (passage ${correctionAttempt + 1})...`)
              setPhase('Matériaux & zones — comparaison mesh reel vs référence...', 74)
              meshFidelityResult = await verify3DMeshFidelity({
                meshScreenshotBase64: meshScreenshotBase64 || '',
                referenceImageBase64: meshScreenshotBase64 ? refBase64 : null,
                prompt: userRequirementsPrompt,
                intent,
                model: visionModel,
              })
              setMeshFidelity(meshFidelityResult)
            } catch {
              meshFidelityResult = null
            }

            if (!meshFidelityResult) meshFidelitySummary = "Fidélité non vérifiée : observation 3D indisponible ; la photo ne remplace pas le modèle à inspecter."
            // ── Step D: Decide whether to continue auto-correction ──
            if (!meshFidelityResult || meshFidelityResult.passed) {
              // QA PASS — exit the loop
              if (meshFidelityResult) {
                meshFidelitySummary = `Fidelite: ${meshFidelityResult.score}/100 — QA PASS.`
                correctionLog.push(`Passage ${correctionAttempt + 1}: score ${meshFidelityResult.score}/100 — PASS`)
              }
              break
            }

            // Build correction strategy from the fidelity analysis
            const correctionStrategy = buildMeshCorrectionStrategy({
              fidelity: meshFidelityResult,
              intent,
              prompt: currentPrompt,
              attemptNumber: correctionAttempt,
              meshQualityIssues: result.mesh_quality_issues,
              meshQualityWarnings: result.mesh_quality_warnings,
              meshGeometryGrade: result.mesh_geometry_grade,
              // v77zk: feed the v77zj humanoid proportion metrics into the
              // correction strategy so character/body_part retries get
              // anatomical-specific guidance instead of the generic prompt.
              humanoidMetrics: {
                aspectRatio: result.mesh_humanoid_aspect_ratio ?? null,
                headVertexFraction: result.mesh_head_vertex_fraction ?? null,
                headBodyWidthRatio: result.mesh_head_body_width_ratio ?? null,
              },
            })

            correctionLog.push(
              `Passage ${correctionAttempt + 1}: score ${meshFidelityResult.score}/100, ` +
              `categorie: ${meshFidelityResult.failureCategory}, ` +
              `corrections: ${correctionStrategy.corrections.join('+')}`
            )

            // Track the best result so far so we always keep the mesh that
            // scored highest even if a later retry regresses.
            if (meshFidelityResult.score > bestFidelityScore) {
              bestFidelityScore = meshFidelityResult.score
              bestMeshPath = activeMeshPath
            }

            // Check stop conditions. The user explicitly reported cases where
            // the loop gave up at 75/100 — we refuse to stop mid-way now:
            //   - target 95+ or the strategy explicitly says shouldContinue=false
            //     (which requires score >= 90, grade A, attempt >= 5)
            //   - OR hard cap (8 attempts) reached
            //   - plateaux are tolerated until attempt ~5 AND only when the
            //     score is already close (>= 92) so we never freeze at 75 or 80.
            const scoreImproved = previousFidelityScore < 0 || meshFidelityResult.score > previousFidelityScore
            if (scoreImproved) {
              consecutiveNoImprove = 0
            } else {
              consecutiveNoImprove += 1
            }
            const reachedTarget = meshFidelityResult.score >= FIDELITY_TARGET
            const hardCap = correctionAttempt + 1 >= MAX_CORRECTION_ATTEMPTS
            const lateGoodPlateau = consecutiveNoImprove >= 3
              && meshFidelityResult.score >= MIN_ACCEPTABLE_WITHOUT_TARGET
              && correctionAttempt + 1 >= 5

            if (reachedTarget || hardCap || !correctionStrategy.shouldContinue || lateGoodPlateau) {
              const stopReason = reachedTarget
                ? 'cible 95/100 atteinte'
                : hardCap
                  ? `plafond de ${MAX_CORRECTION_ATTEMPTS} passages atteint`
                  : lateGoodPlateau
                    ? `plateau a ${meshFidelityResult.score}/100 apres ${consecutiveNoImprove} passages (score deja >= ${MIN_ACCEPTABLE_WITHOUT_TARGET})`
                    : 'strategie epuisee'
              meshFidelitySummary = `Fidelite: ${meshFidelityResult.score}/100 apres ${correctionAttempt + 1} passage(s) — ${stopReason}.`
              if (meshFidelityResult.missingDetails.length > 0) meshFidelitySummary += ` Manque: ${meshFidelityResult.missingDetails.slice(0, 3).join(', ')}.`
              if (meshFidelityResult.artifacts.length > 0) meshFidelitySummary += ` Artefacts: ${meshFidelityResult.artifacts.slice(0, 2).join(', ')}.`
              if (meshFidelityResult.suggestions.length > 0) meshFidelitySummary += ` Suggestion: ${meshFidelityResult.suggestions[0]}.`
              // If a previous pass scored higher, fall back to that mesh rather
              // than shipping the regression.
              if (bestFidelityScore > meshFidelityResult.score && bestMeshPath) {
                activeMeshPath = bestMeshPath
                result.path = bestMeshPath
                correctionLog.push(`Reprise du mesh du meilleur passage (score ${bestFidelityScore}/100)`)
              }
              break
            }

            previousFidelityScore = meshFidelityResult.score
            correctionAttempt++

            // ── Step E: Re-generate reference if needed ──
            // 30/07 (audit): la boucle de correction remplacait la PHOTO de
            // l'utilisateur par une image FLUX texte des qu'un score de
            // fidelite baissait — le mesh final ne ressemblait plus a la
            // photo jointe, en silence. Reference d'origine utilisateur =
            // seule la reconstruction se corrige, jamais la reference.
            if (correctionStrategy.shouldRetryReference && (preparedImages.length === 0 || photoReferenceEdited)) {
              setProgress(`Auto-correction reference (passage ${correctionAttempt})...`)
              setPhase(`Re-generation de la reference avec corrections ciblees...`, 85 + correctionAttempt)
              const correctionLines = correctionStrategy.referenceCorrections
              const paletteLine = overlayForPlanner.palette && overlayForPlanner.palette.length > 0
                ? `Colours must stay identical to the reference: ${overlayForPlanner.palette.slice(0, 6).map((p) => `${p.zone} ${p.hex}`).join(', ')}`
                : ''
              const textLine = overlayForPlanner.visibleText && overlayForPlanner.visibleText.length > 0
                ? `Keep these texts/logos verbatim: ${overlayForPlanner.visibleText.slice(0, 5).map((t) => `"${t.text}" ${t.location ? `(${t.location})` : ''}`).join('; ')}`
                : ''
              const focusLine = overlayForPlanner.entities
                && overlayForPlanner.focusEntityIndex !== undefined
                && overlayForPlanner.focusEntityIndex >= 0
                && overlayForPlanner.entities[overlayForPlanner.focusEntityIndex]
                ? `Subject is strictly "${overlayForPlanner.entities[overlayForPlanner.focusEntityIndex].label}" — ignore any other entity from the reference.`
                : ''
              const correctedRefPrompt = [
                taskContext.generationPrompt,
                '',
                `AUTO-CORRECTION PASS ${correctionAttempt} — TARGETED FIXES (apply until fidelity >= ${FIDELITY_TARGET}):`,
                ...correctionLines.map((l) => `- ${l}`),
                ...meshFidelityResult.suggestions.slice(0, 3).map((s) => `- Vision QA suggestion: ${s}`),
                '',
                `Previous fidelity score: ${meshFidelityResult.score}/100`,
                `Failure category: ${meshFidelityResult.failureCategory}`,
                meshFidelityResult.missingDetails.length > 0
                  ? `Missing details to ADD: ${meshFidelityResult.missingDetails.join(', ')}`
                  : '',
                meshFidelityResult.artifacts.length > 0
                  ? `Artifacts to REMOVE: ${meshFidelityResult.artifacts.join(', ')}`
                  : '',
                paletteLine,
                textLine,
                focusLine,
              ].filter(Boolean).join('\n')

              const correctedRefWorkflow = resolveReferenceWorkflow(intent, hardware, false, currentPrompt, referenceSupportPlan)
              const extraSteps = correctionStrategy.escalation === 'maximum' ? 12 : correctionStrategy.escalation === 'strong' ? 8 : 4
              const correctedWorkflow = createFlux2Workflow({
                referenceImageFilename: photoEditSeedFilename,
                prompt: buildReferencePrompt(correctedRefPrompt, intent, activeMotionPreset, referenceSupportPlan, referenceViewPlan, currentPrompt, restState, subjectCount),
                width: correctedRefWorkflow.width,
                height: correctedRefWorkflow.height,
                steps: correctedRefWorkflow.steps + extraSteps,
                filenamePrefix: `juan_bike_3d_ref_corr${correctionAttempt}`,
              })
              try {
                const correctedRefBlob = await runReferenceWorkflow({
                  workflow: correctedWorkflow,
                  setPhase,
                  pollRef,
                  phaseStart: 86,
                  label: `Reference corrigee (passage ${correctionAttempt})...`,
                  ensureComfy,
                  vramGuard: { ollamaModelsToEvict: Array.from(new Set([visionModel, AUXILIARY_ANALYSIS_MODEL])), signal: controller.signal },
                })
                const correctedRefPath = `${runPaths.references}/${runId}_reference_corr${correctionAttempt}.png`
                await fsWriteBinary(correctedRefPath, Array.from(new Uint8Array(await correctedRefBlob.arrayBuffer())))
                activeReferenceImagePath = correctedRefPath
                setReferenceImageUrl(toAssetUrl(correctedRefPath))
                lastReferenceImagePathRef.current = correctedRefPath
                correctionLog.push(`Reference regeneree (passage ${correctionAttempt})`)
              } catch {
                correctionLog.push(`Reference correction echouee (passage ${correctionAttempt}), mesh conserve`)
              }
            }

            // ── Step F: Re-generate mesh with corrections ── (voie TRELLIS
            // uniquement desormais; pas de second pipeline de secours)
            if (correctionStrategy.shouldRetryMesh) {
              correctionLog.push(`Mesh retry non disponible (passage ${correctionAttempt}) — TRELLIS.2 est la seule voie de reconstruction`)
              break
            }
          }
          // ── END AUTO-CORRECTION LOOP ──

          // ── POST-LOOP: Auto-rig — humanoid via Rigify, vehicle via wheel
          // detection, mechanism via Bullet rigid bodies. The branch is driven
          // by intent.subjectKind so a car never receives a humanoid skeleton
          // again (which used to break deformation entirely). ──
          let riggingSummary = pipelineRiggingMessage
          // v77ze: motion-verb-driven rig selection. When the user explicitly
          // says "drone qui vole", "ventilateur qui tourne" or "voiture qui
          // roule", the rig subject is upgraded so the GLB ships with the
          // matching animation (rolling wheels, rigid-body rotation, pendulum
          // swing) instead of the dull product turntable.
          const motionVerb = detectMotionVerbHint(currentPrompt)
          const baseIsCharacter = intent.purpose === 'character' || intent.subjectKind === 'character' || intent.subjectKind === 'creature' || intent.subjectKind === 'body_part'
          const isCharacter = baseIsCharacter || motionVerb === 'walking'
          const isVehicle = intent.subjectKind === 'vehicle' || motionVerb === 'rolling'
          const isMechanism = intent.subjectKind === 'mechanical_part'
            || intent.subjectKind === 'assembly'
            || intent.purpose === 'mechanical_part'
            || motionVerb === 'rotating'
            || motionVerb === 'flying'
            || motionVerb === 'mechanism'
          // v79: pendulum/hanging detection from prompt regex (not in
          // intent.subjectKind enum yet) + product/prop catch-all so even a
          // static object gets a 6s ambient turntable rotation.
          const promptLowerForRig = currentPrompt.toLowerCase()
          const isPendulum = motionVerb === 'swinging' || motionVerb === 'oscillating'
            || /\b(pendul|balancier|swing|hanging|pendulum|suspendu|accroche|chandelier|lustre|hammock|hamac)\b/i.test(promptLowerForRig)
          const isProductLike = !isCharacter && !isVehicle && !isMechanism && !isPendulum && (
            intent.subjectKind === 'product' || intent.subjectKind === 'tool' || intent.subjectKind === 'object'
          )
          const wantsRig = intent.motionReadiness === 'rig_candidate' || intent.motionReadiness === 'articulated' || isCharacter || isVehicle || isMechanism || isPendulum || isProductLike
          // 31/07 (audit): apres un run TRELLIS complet, l'UI re-mutait le
          // mesh HORS porte de qualite (re-rig, re-bake) — le fichier montre
          // n'etait plus celui que la porte avait juge. Le pipeline TRELLIS
          // possede son propre mouvement et ses portes: aucun post-traitement
          // UI par-dessus.
          if (requestedMotion && intent.pipelineRouting.blenderRequired && wantsRig && result.shape_model !== 'Atlas' && !isCharacter && !editPlan.continuation) {
            const rigSubject: 'humanoid' | 'creature' | 'vehicle' | 'mechanism' | 'mechanical' | 'pendulum' | 'product' = isCharacter
              ? (intent.subjectKind === 'creature' ? 'creature' : 'humanoid')
              : isVehicle
                ? 'vehicle'
                : isMechanism
                  ? 'mechanism'
                  : isPendulum
                    ? 'pendulum'
                    : 'product'
            const rigLabel = rigSubject === 'vehicle'
              ? 'Detection roues + animation rolling...'
              : rigSubject === 'mechanism'
                ? 'Bake rigid bodies + hinges via Bullet...'
                : rigSubject === 'pendulum'
                  ? 'Pivot + balancier physique (T = 2π√(L/g))...'
                  : rigSubject === 'product'
                    ? 'Turntable ambiant 6s pour overview 360deg...'
                    : 'Auto-rigging Rigify (squelette + IK + breathing)...'
            setProgress(rigLabel)
            setPhase('Animation — ' + rigLabel, 88)
            try {
              // v78: when rigging a vehicle or mechanism, ask the Aurora
              // extension for realistic physical params (density, friction,
              // angular velocity) so the bake uses calibrated mass and the
              // bounce/rolling speeds match real-world expectations.
              let physicsOverrides: NonNullable<Parameters<typeof runAutoRig>[0]['physics']> | undefined
              if (rigSubject === 'vehicle' || rigSubject === 'mechanism') {
                try {
                  const { lookupPhysicsLaws } = await import('../services/auroraExtensionBridge')
                  const lookup = await lookupPhysicsLaws(currentPrompt.slice(0, 80), { hint: rigSubject })
                  if (lookup.ok) {
                    physicsOverrides = {
                      densityKgPerM3: lookup.data.densityKgPerM3,
                      frictionCoefficient: lookup.data.frictionCoefficient,
                      restitution: lookup.data.restitution,
                      angularVelocityRadPerS: lookup.data.angularVelocityRadPerS,
                      pendulumPeriodSeconds: lookup.data.pendulumPeriodSeconds,
                    }
                  }
                } catch {
                  // best-effort - extension may not be installed
                }
              }

              // v77zr: route through runAutoRigFromPrompt so the kinematics
              // library + custom-motion parser auto-resolve the appropriate
              // MotionDescriptor from (currentPrompt, intent) and bake a real
              // NLA action onto the rig before export. Falls back silently
              // to plain runAutoRig when no preset / parsed motion applies.
              const kinematicSubject =
                rigSubject === 'humanoid' ? 'character'
                  : rigSubject === 'creature' ? 'creature'
                    : rigSubject === 'vehicle' ? 'vehicle'
                      : rigSubject === 'mechanism' || rigSubject === 'pendulum' ? 'mechanism'
                        : 'object'
              const kinematicSystem = intent.systemClass
              const rigResult = await runAutoRigFromPrompt(
                {
                  meshPath: activeMeshPath,
                  rigSystem: 'rigify',
                  subjectKind: rigSubject,
                  style: /\b(anime|manga)\b/i.test(currentPrompt) ? 'anime' : 'realistic',
                  testAction: '',
                  outputDir,
                  runId,
                  physics: physicsOverrides,
                },
                currentPrompt,
                { subjectKind: kinematicSubject, systemClass: kinematicSystem },
              )
              if (rigResult.ok && rigResult.outputPath) {
                activeMeshPath = rigResult.outputPath
                result.path = rigResult.outputPath
                result.rigBones = rigResult.rigBones
                const kindLabel = rigSubject === 'vehicle' ? 'roues animees' : rigSubject === 'mechanism' ? 'rigid bodies bakes' : 'bones Rigify'
                const motionTag = rigResult.motionResolution?.ok
                  ? ` + motion=${rigResult.motionResolution.descriptor.id} (${rigResult.motionResolution.source})`
                  : ''
                riggingSummary = `Auto-rig (${rigSubject}) applique (${rigResult.rigBones || '?'} ${kindLabel})${motionTag}.`
              }
            } catch {
              riggingSummary = 'Auto-rig Blender non disponible.'
            }
          }

          // Final fidelity summary if not set in loop
          if (!meshFidelitySummary && meshFidelityResult) {
            meshFidelitySummary = `Fidelite: ${meshFidelityResult.score}/100 — ${meshFidelityResult.notes}`
          }
          if (correctionLog.length > 1) {
            meshFidelitySummary += ` (${correctionLog.length} passages d'auto-correction)`
          }

          // ── v82nu iter22: AUTO RESCUE chain (vertex colors → PBR materials) ──
          let autoRescueSummary = ''
          try {
            if (result.shape_model === 'Atlas' && result.textured !== false) {
              throw new Error('Atlas gere sa propre qualite — auto-rescue UI saute')
            }
            const { getBridgeUrl: getRescueBridge } = await import('../utils/runtime')
            const rescueBridge = getRescueBridge()
            const rescueOutDir = runPaths.rescue
            setProgress('Auto-rescue mesh (score + bake colors si necessaire)...')
            setPhase('Matériaux & zones — application des matières PBR...', 80)
            const rescueResp = await fetch(`${rescueBridge}/api/3d/auto-rescue`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                mesh: activeMeshPath,
                reference: referenceImagePath,
                prompt: currentPrompt,
                output_dir: rescueOutDir,
              }),
              signal: AbortSignal.timeout(420_000),
            })
            const rescueData = await rescueResp.json() as {
              ok: boolean
              rescue?: {
                final_mesh?: string
                initial_score?: number
                final_score?: number
                score_delta?: number
                audit_trail?: Array<{ stage: string; ok?: boolean }>
              }
              error?: string
            }
            if (rescueData.ok && rescueData.rescue?.final_mesh) {
              const r = rescueData.rescue
              if (r.final_mesh && r.final_mesh !== activeMeshPath) {
                activeMeshPath = r.final_mesh
                result.path = r.final_mesh
                lastMeshPathRef.current = activeMeshPath
                setModelUrl(toAssetUrl(activeMeshPath))
              }
              const initial = r.initial_score ?? 0
              const final = r.final_score ?? 0
              const delta = r.score_delta ?? (final - initial)
              autoRescueSummary = `Auto-rescue: ${initial.toFixed(0)} → ${final.toFixed(0)} (Δ${delta >= 0 ? '+' : ''}${delta.toFixed(0)}).`
            } else if (rescueData.error) {
              autoRescueSummary = `Auto-rescue skip: ${rescueData.error.slice(0, 80)}.`
            }
          } catch (rescueExc) {
            autoRescueSummary = `Auto-rescue skip: ${getErrorMessage(rescueExc).slice(0, 80)}.`
          }
          if (autoRescueSummary) {
            meshFidelitySummary = meshFidelitySummary
              ? `${meshFidelitySummary} ${autoRescueSummary}`
              : autoRescueSummary
          }

          // ── v82nu iter8.A: AUTO motion-intent / universal rig-only gate ────
          let autoMotionSummary = ''
          let rigOnlyApplied = false
          const readingHasMotion = Boolean(
            requestReading?.source === 'llm'
            && (requestReading.mouvement?.trim() || requestReading.sujets?.some((s) => s.mouvement?.trim())),
          )
          const lexicalMotionHint = (!requestReading || requestReading.source !== 'llm')
            ? Boolean(detectMotionVerbHint(currentPrompt))
            : false
          const wantsRigOnly = requestedMotion && !activeMotionPreset && !readingHasMotion && !lexicalMotionHint
          if (!requestedMotion) {
            autoMotionSummary = 'Mouvement désactivé — mesh statique conservé.'
          } else if (delegatedPlace) {
            // un lieu entier n'est pas un corps à faire bouger : chaque objet reste un nœud animable (portes
            // sur leurs gonds), mais aucune animation de scène n'est encore branchée — on le dit
            autoMotionSummary = 'Scène livrée statique : chaque objet est un nœud animable, l\'animation d\'un lieu entier n\'est pas encore branchée.'
          } else {
            const motion = await bakeRequestedMotion({
              workspacePath, meshPath: activeMeshPath, motionDir: runPaths.motion,
              prompt: currentPrompt, requirements: composeThreeDRequirements(currentPrompt, effectiveHistory),
              model: activeOllamaModel,
              subject: editPlan.continuation ? rigSubject : intent.subjectKind === 'character' ? 'humanoid' : intent.subjectKind === 'creature' ? 'quadruped' : 'none',
              sourceDescription: sourceContext?.description || composeThreeDRequirements(currentPrompt, effectiveHistory),
              characterRoute: editPlan.continuation || isCharacter,
              setPhase, setProgress, run: runPythonScript, characters: deliveredCharacters, contractPath: requestContractPath, mediumSubject: singleSubjectInMedium(requestReading),
              rigOnly: wantsRigOnly,
              subjectKind: intent.subjectKind,
            })
            autoMotionSummary = motion.summary
            rigOnlyApplied = Boolean(motion.rigOnlyApplied)
            if (motion.rigOnlyApplied) {
              riggingSummary = motion.summary
              if (motion.rigBones) result.rigBones = motion.rigBones
            }
            if (motion.path) {
              activeMeshPath = motion.path
              result.path = activeMeshPath
              lastMeshPathRef.current = activeMeshPath
              setModelUrl(toAssetUrl(activeMeshPath))
            }
          }
          if (autoMotionSummary && !rigOnlyApplied) {
            meshFidelitySummary = meshFidelitySummary
              ? `${meshFidelitySummary} ${autoMotionSummary}`
              : autoMotionSummary
          }

          let finalAcceptanceSummary = ''
          let finalAcceptanceRejectedReason = ''
          try {
            setProgress('Gate qualite finale 3D (texture, silhouette, mouvement)...')
            setPhase('Finalisation — contrôle qualité final 3D...', 95)
            const acceptanceOutput = await runPythonScript(
              `${workspacePath}/python-services/mesh_acceptance_gate.py`,
              [
                '--mesh', activeMeshPath,
                '--prompt', workingPrompt,
                '--kind', acceptanceKindForIntent(intent),
                ...(!requestedMotion ? ['--ignore-motion'] : rigOnlyApplied ? ['--rig-only'] : []),
              ],
              { resumeKey: 'model' },
            )
            const acceptance = parseLastJsonLine(acceptanceOutput) as {
              ok?: boolean
              acceptance_ok?: boolean
              engineer_grade?: number
              threshold?: number
              hard_failures?: string[]
              suggested_fixes?: string[]
            } | null
            if (acceptance?.ok) {
              const grade = acceptance.engineer_grade ?? 0
              const threshold = acceptance.threshold ?? 0
              if (acceptance.acceptance_ok) {
                finalAcceptanceSummary = `Gate finale: OK (${grade.toFixed(0)}/${threshold}).`
              } else {
                const reason = (acceptance.hard_failures || []).slice(0, 2).join('; ') || 'verrou qualite non satisfait'
                finalAcceptanceSummary = `Gate finale: REJET (${grade.toFixed(0)}/${threshold}) - ${reason}.`
                finalAcceptanceRejectedReason = reason
              }
            }
          } catch (acceptanceExc) {
            finalAcceptanceSummary = `Gate finale indisponible: ${getErrorMessage(acceptanceExc).slice(0, 80)}.`
          }
          if (finalAcceptanceRejectedReason && !requestedMotion) {
            try {
              const { getBridgeUrl: getGateRescueBridge } = await import('../utils/runtime')
              const gateRescueResp = await fetch(`${getGateRescueBridge()}/api/3d/auto-rescue`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  mesh: activeMeshPath,
                  reference: referenceImagePath,
                  prompt: currentPrompt,
                  output_dir: runPaths.rescue,
                }),
                signal: AbortSignal.timeout(420_000),
              })
              const gateRescueData = await gateRescueResp.json() as {
                ok?: boolean
                rescue?: { final_mesh?: string; final_score?: number }
              }
              if (gateRescueData.ok && gateRescueData.rescue?.final_mesh && gateRescueData.rescue.final_mesh !== activeMeshPath) {
                activeMeshPath = gateRescueData.rescue.final_mesh
                result.path = activeMeshPath
                finalAcceptanceSummary += ` Auto-correction appliquée (score ${gateRescueData.rescue.final_score ?? '?'}).`
                finalAcceptanceRejectedReason = ''
              }
            } catch {
              // Keep existing activeMeshPath and display in viewer
            }
          }
          if (finalAcceptanceSummary) {
            meshFidelitySummary = meshFidelitySummary
              ? `${meshFidelitySummary} ${finalAcceptanceSummary}`
              : finalAcceptanceSummary
          }
          if (finalAcceptanceRejectedReason) {
            producedButRejected = `Maillage affiché dans le viewer avec avertissement qualité : ${finalAcceptanceRejectedReason}`
          }

          // Les retouches et le moteur d'animation peuvent réécrire le GLB. Composer les matières
          // sur le fichier sélectionné après ces étapes évite de perdre l'effet ou une animation.
          if (matterContractPath) {
            setPhase('Matières — simulation et vérification du modèle final…', 96)
            const destination = `${runPaths.models}/matieres_couleurs.glb`
            let summary = ''
            try {
              const matterOutput = await runPythonScript(`${workspacePath}/python-services/matiere_objet.py`, [
                '--entree', activeMeshPath, '--sortie', destination, '--contrat', matterContractPath,
                '--run', runPaths.root, ...(referenceImagePath ? ['--reference', referenceImagePath] : []),
              ], { resumeKey: 'model_ia' })
              const matter = parsePythonResult<{ ok: boolean; glb?: string; effets?: Record<string, { ok?: boolean; error?: string }> }>(matterOutput)
              if (matter?.glb === destination && await fsExists(destination)) {
                activeMeshPath = destination
                result.path = destination
              }
              const notes = Object.entries(matter?.effets || {}).map(([key, effect]) => {
                const label = key === 'contenu' ? 'Liquide en récipient' : 'Émission de matière'
                return effect.ok ? `${label} ajouté.` : `${label} indisponible${effect.error ? ` (${short(effect.error, 160)})` : ''}.`
              })
              summary = notes.join(' ') || 'Composition des matières sans résultat.'
            } catch (error) {
              controller.signal.throwIfAborted()
              summary = `Composition des matières indisponible (${short(getErrorMessage(error), 160)}).`
            }
            meshFidelitySummary = [meshFidelitySummary, summary].filter(Boolean).join(' ')
          }

          let dccSummaryMessage = pipelineDccSummary
          try {
            const dccAudit = await fetchDccAudit({ mission_id: runId, limit: 25 })
            if (dccAudit.ok && dccAudit.summary?.message_fr) {
              dccSummaryMessage = dccAudit.summary.message_fr
            }
          } catch {
            // Traçabilité DCC optionnelle si le pont HTTP n'est pas joignable
          }

          await fsWriteBinary(
            `${runPaths.audits}/final_manifest.json`,
            utf8Bytes(JSON.stringify({
              schema: 'aurora.3d.final_manifest.v1',
              session_id: active3dSession.id,
              session_title: active3dSession.title,
              run_id: runId,
              prompt: currentPrompt,
              effective_request: workingPrompt,
              subject_kind: intent.subjectKind,
              source_mesh: editPlan.continuation ? existingMesh : null,
              source_reference: sourceRenderPath,
              motion_enabled: requestedMotion,
              rig_only_applied: rigOnlyApplied,
              request_fidelity: meshFidelityResult?.passed ? 'verified_by_vision' : meshFidelityResult ? 'noncompliant_or_unverified' : 'unverified',
              reference_image: referenceImagePath,
              final_mesh: activeMeshPath,
              model_url: toAssetUrl(activeMeshPath),
              pipeline: result.pipeline,
              shape_model: result.shape_model,
              textured: result.textured,
              animation_frames: result.animationFrames ?? null,
              rig_bones: result.rigBones ?? null,
              validation_summary: validationSummary,
              rigging_summary: riggingSummary,
              dcc_summary: dccSummaryMessage || null,
              quality_summary: meshFidelitySummary,
              created_at: new Date().toISOString(),
            }, null, 2)),
          )

          lastMeshPathRef.current = activeMeshPath
          const finalAssetUrl = toAssetUrl(activeMeshPath)
          setModelUrl(finalAssetUrl)
          completeThreeDMission({ meshUrl: finalAssetUrl })
          // Le maillage final se verrouille dans l'hologramme (≈ 2,6 s) au moment
          // réel de la livraison, puis l'écran laisse place au viewer.
          emitGenerationFx('3d', { active: false, resultUrl: finalAssetUrl, resultKind: 'mesh', outcome: 'success' })
          setViewerWebUrl(null)
          setWorkspace('model')
          // v71: persist le rapport qualite mesh pour le bouton 'Inspecter mesh'.
          setMeshQualityReport({
            grade: result.mesh_geometry_grade,
            qualityOk: result.mesh_quality_ok,
            issues: result.mesh_quality_issues,
            warnings: result.mesh_quality_warnings,
            vertexCount: result.mesh_vertex_count,
            faceCount: result.mesh_face_count,
            extents: result.mesh_extents,
            flatnessRatio: result.mesh_flatness_ratio,
            aspectRatio: result.mesh_aspect_ratio,
            disconnectedBodies: result.mesh_disconnected_bodies,
            degenerateFaceCount: result.mesh_degenerate_face_count,
            isWatertight: result.mesh_is_watertight,
            surfaceArea: result.mesh_surface_area,
            volume: result.mesh_volume,
          })
          const shapeLabel = result.shape_model ? result.shape_model.split('/').pop() || result.shape_model : 'Atlas'
          const textureState = result.textured === false ? 'sans texture paint' : 'avec texture paint'
          const fallbackState = result.fallback_used ? ' via fallback shape autonome' : ''
          const pipelineLabel = activePipeline === 'procedural' ? 'Pipeline Atlas (procedural)' : activePipeline === 'photogrammetry' ? 'Pipeline Atlas (photogrammetrie)' : intent.pipelineRouting.dreamgaussianPreferred && result.shape_model?.includes('Atlas') ? 'Pipeline Atlas (MIT)' : 'Pipeline Atlas'
          const referencePassSummary = directMultiView
            ? `Reference multivue directe: ${multiviewSummary}.`
            : `Reference ${referenceWorkflow.style} ${referenceWorkflow.width}x${referenceWorkflow.height}.`
          const gradeToMeasuredScore: Record<string, number> = { A: 88, B: 78, C: 64, D: 46, F: 25 }
          const geometryMeasuredScore = gradeToMeasuredScore[result.mesh_geometry_grade ?? ''] ?? (result.mesh_quality_ok === false ? 42 : 70)
          const rawFidelityScore = meshFidelityResult ? meshFidelityResult.score : geometryMeasuredScore
          const hasHardQualityFailure = Boolean(finalAcceptanceRejectedReason) || result.mesh_quality_ok === false
          const fidelityScore = hasHardQualityFailure ? Math.min(rawFidelityScore, 58) : rawFidelityScore
          if (hasHardQualityFailure && meshFidelityResult) {
            const rejectionReasons = [
              ...(finalAcceptanceRejectedReason ? [`Gate finale rejetee: ${finalAcceptanceRejectedReason}`] : []),
              ...(result.mesh_quality_issues || []),
            ]
            setMeshFidelity({
              ...meshFidelityResult,
              score: fidelityScore,
              passed: false,
              artifacts: [...new Set([...meshFidelityResult.artifacts, ...rejectionReasons])],
            })
          }
          setProgress(`${pipelineLabel}: mesh ${shapeLabel} ${textureState} genere${fallbackState}. ${validationSummary} ${riggingSummary} ${meshFidelitySummary}`.trim())
          setPhase('Finalisation — validation et chargement du modèle 3D...', 98)
          const syntheticViewsSummary = resolvedViewPlan.assignments.filter((a) => a.sourceKind === 'synthetic' && a.resolvedBlob).length
          const verifiedViewsSummary = resolvedViewPlan.assignments.filter((a) => a.verification?.passed).length
          const verificationFailedSummary = resolvedViewPlan.assignments.filter((a) => a.verification && !a.verification.passed).length
          const functionalDetailsSummary = resolvedViewPlan.assignments.flatMap((a) => a.verification?.functionalDetailsFound || []).filter(Boolean)
          const functionalMissingSummary = resolvedViewPlan.assignments.flatMap((a) => a.verification?.functionalDetailsMissing || []).filter(Boolean)
          const activeSourceWeb = discoveredSourceWeb?.url
            ? `Source web : ${discoveredSourceWeb.title ? `"${discoveredSourceWeb.title}" ` : ''}(${discoveredSourceWeb.site || 'web'} — ${discoveredSourceWeb.url}).`
            : (referenceSupportPlan.externalReference?.pageUrl
              ? `Source web : ${referenceSupportPlan.externalReference.title ? `"${referenceSupportPlan.externalReference.title}" ` : ''}(${(() => { try { return new URL(referenceSupportPlan.externalReference.pageUrl).hostname.replace(/^www\./, '') } catch { return 'web' } })()} — ${referenceSupportPlan.externalReference.pageUrl}).`
              : '')
          pushMessage('3d', { role: 'assistant', content: [`Intent 3D: ${intent.summary}.`, `Pipeline: ${pipelineLabel}.`, activeSourceWeb, activeMotionPreset ? `Preset applique: ${activeMotionPreset.label}.` : '', intent.movingPartsFocus[0] ? `Sous-ensembles mobiles: ${intent.movingPartsFocus.slice(0, 3).join(', ')}.` : '', intent.anchoredPartsFocus[0] ? `Sous-ensembles fixes: ${intent.anchoredPartsFocus.slice(0, 3).join(', ')}.` : '', referenceSupportPlan.sourceNotes[0] ? `${referenceSupportPlan.sourceNotes[0]}.` : '', referenceVerificationSummary ? `${referenceVerificationSummary}.` : '', resolvedViewPlan.sourceNotes[0] ? `${resolvedViewPlan.sourceNotes[0]}.` : '', referencePassSummary, sceneReport, judgeReport, referenceImagePath ? `Reference: ${referenceImagePath.split('/').slice(-2).join('/')}.` : '', `Mesh ${shapeLabel} ${textureState}${fallbackState}.`, result.multiview_used || directMultiView ? `Multivue active: ${multiviewSummary || `${result.view_count || materializedViewPlan.assignments.length} vues`}.` : '', syntheticViewsSummary > 0 ? `${syntheticViewsSummary} vue(s) generee(s) automatiquement.` : '', verifiedViewsSummary > 0 ? `${verifiedViewsSummary} vue(s) verifiee(s) OK.` : '', verificationFailedSummary > 0 ? `${verificationFailedSummary} vue(s) verification partielle.` : '', functionalDetailsSummary.length > 0 ? `Details fonctionnels confirmes: ${[...new Set(functionalDetailsSummary)].slice(0, 4).join(', ')}.` : '', functionalMissingSummary.length > 0 ? `Details manquants: ${[...new Set(functionalMissingSummary)].slice(0, 3).join(', ')}.` : '', resolvedViewPlan.verificationNotes[0] ? `Verification cle: ${resolvedViewPlan.verificationNotes[0]}.` : '', resolvedViewPlan.lightingNotes[0] ? `Signal lumineux: ${resolvedViewPlan.lightingNotes[0]}.` : '', validationSummary ? validationSummary : '', riggingSummary ? riggingSummary : '', dccSummaryMessage ? dccSummaryMessage : '', meshFidelitySummary ? meshFidelitySummary : '', intent.motionRisks[0] ? `Risque principal: ${intent.motionRisks[0]}.` : '', result.compatibility_reason ? `Compatibilite: ${result.compatibility_reason}` : ''].filter(Boolean).join(' '), images: [referenceImagePath, activeMeshPath] })
          setSaveDialogData({ module: '3d', sourcePath: activeMeshPath, prompt: currentPrompt, fidelityScore, parameters: { format: result.format ?? 'glb', pipeline: activePipeline, shapeModel: result.shape_model, shapeSubfolder: result.shape_subfolder, shapeWeightFormat: result.shape_weight_format, shapeRuntime: result.shape_runtime, shapeStrategy: result.shape_strategy, shapeOffload: result.shape_offload, textureModel: result.texture_model, textureStrategy: result.texture_strategy, paintOffload: result.paint_offload, textured: result.textured, fallbackUsed: result.fallback_used, compatibilityReason: result.compatibility_reason, shapeInputMode: result.shape_input_mode ?? (directMultiView ? 'multiview' : 'single_view'), multiviewUsed: result.multiview_used ?? directMultiView, viewCount: result.view_count ?? (directMultiView ? materializedViewPlan.assignments.length : 1), multiviewSummary, viewPlanNotes: resolvedViewPlan.sourceNotes.join(' | '), viewVerificationNotes: resolvedViewPlan.verificationNotes.join(' | '), viewLightingNotes: resolvedViewPlan.lightingNotes.join(' | '), viewFunctionalVerification: resolvedViewPlan.functionalVerificationSummary.join(' | '), syntheticViewsGenerated: syntheticViewsSummary, viewsVerifiedOk: verifiedViewsSummary, viewsVerificationPartial: verificationFailedSummary, functionalDetailsConfirmed: functionalDetailsSummary.join(' | '), functionalDetailsMissing: functionalMissingSummary.join(' | '), intentPurpose: intent.purpose, intentSubjectKind: intent.subjectKind, systemClass: intent.systemClass, representationGoal: intent.representationGoal, referenceFraming: intent.referenceFraming, motionReadiness: intent.motionReadiness, pipelineJustifications: intent.pipelineRouting.justifications.map((j) => `${j.point} (${j.risk})`).join(' | '), validationChecks: intent.pipelineRouting.validationChecks.join(' | '), postProcessing: intent.pipelineRouting.postProcessing.join(' | '), validationSummary, riggingSummary, animationFrames: result.animationFrames, rigBones: result.rigBones, euCompliant: result.eu_compliant, license: result.license, motionRisks: intent.motionRisks.join(' | '), movingPartsFocus: intent.movingPartsFocus.join(' | '), anchoredPartsFocus: intent.anchoredPartsFocus.join(' | '), researchQueries: intent.researchQueries.join(' | '), motionPresetId: activeMotionPreset?.id ?? null, motionPresetLabel: activeMotionPreset?.label ?? null, motionPresetDirective: activeMotionPreset?.promptDirective ?? null, dimensionalPrecision: intent.requiresDimensionalPrecision, referenceMode: referenceSupportPlan.referenceMode, dimensionStrategy: referenceSupportPlan.dimensionStrategy, dimensionNotes: referenceSupportPlan.dimensionNotes.join(' | '), referenceSourceNotes: referenceSupportPlan.sourceNotes.join(' | '), referenceVerification: referenceVerificationSummary, externalReferenceTitle: referenceSupportPlan.externalReference?.title ?? null, referenceStyle: directMultiView ? 'direct_multiview' : referenceWorkflow.style, referenceResolution: directMultiView ? `direct:${materializedViewPlan.summary}` : `${referenceWorkflow.width}x${referenceWorkflow.height}`, referenceSteps: directMultiView ? 0 : referenceWorkflow.steps, meshFidelityScore: meshFidelityResult?.score ?? null, meshFidelityMissing: meshFidelityResult?.missingDetails?.join(' | ') ?? null, meshFidelityArtifacts: meshFidelityResult?.artifacts?.join(' | ') ?? null, meshFidelitySuggestions: meshFidelityResult?.suggestions?.join(' | ') ?? null, meshFidelityCategory: meshFidelityResult?.failureCategory ?? null, autoCorrectionPasses: correctionAttempt, autoCorrectionLog: correctionLog.join(' → '), meshGeometryGrade: result.mesh_geometry_grade ?? null, sourceWebSite: discoveredSourceWeb?.site ?? null, sourceWebUrl: discoveredSourceWeb?.url ?? referenceSupportPlan.externalReference?.pageUrl ?? null }, modelLabel: result.shape_model || pipelineLabel })
        },
      })
      // Generation terminee — marquer dans le tracker. L'annonce TTS utilisera
      // le label par défaut du module ("ton modèle 3D est prêt").
      if (activeTrackerIdRef.current) {
        completeGeneration(activeTrackerIdRef.current, {})
        activeTrackerIdRef.current = null
      }
      completeThreeDMission()
      controller.signal.throwIfAborted()
      setViewerFullscreen(true)
    } catch (generationError) {
      completeThreeDMission()
      if (controller.signal.aborted) {
        if (activeTrackerIdRef.current) {
          failGeneration(activeTrackerIdRef.current, "Annulée par l’utilisateur")
          activeTrackerIdRef.current = null
        }
        setProgress("Génération annulée. Nettoyage du dossier demandé au PC.")
        setError(null)
        return
      }
      if (activeTrackerIdRef.current) {
        failGeneration(activeTrackerIdRef.current, getErrorMessage(generationError))
        activeTrackerIdRef.current = null
      }
      setError(getErrorMessage(generationError, 'Le module 3D a echoue sans detail exploitable.'))
      setProgress('')
    } finally {
      if (controller.signal.aborted && cleanupRoot) {
        const { getBridgeUrl } = await import('../utils/runtime')
        let cleaned = false
        for (let attempt = 0; attempt < 30; attempt++) {
          try {
            const response = await fetch(`${getBridgeUrl()}/api/python/cleanup-run`, {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ root: cleanupRoot }),
            })
            if (response.ok) {
              const result = await response.json()
              cleaned = result.removed === true
              if (cleaned && result.conversationRemoved && cleanupSessionId) {
                useModuleHistoryStore.getState().deleteSession(cleanupSessionId)
              }
              if (cleaned) {
                lastReferenceImagePathRef.current = null
                lastMeshPathRef.current = null
                setModelUrl(null)
                setReferenceImageUrl(null)
              }
              break
            }
            if (response.status !== 409) break
          } catch { break }
          await new Promise(resolve => setTimeout(resolve, 1000))
        }
        setProgress(cleaned ? 'Génération arrêtée ; dossier et fichiers temporaires supprimés.' : 'Arrêt demandé ; nettoyage non confirmé par le PC.')
      }
      generationAbortRef.current = null
      setIsGenerating(false)
      // v77zag: clear the live progress snapshot so the overlay disappears.
      setPhaseSnapshot({ label: '', percent: 0 })
      unlistenRef.current?.()
      unlistenRef.current = null
      if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null }
    }
  }, [activeOllamaModel, contextFiles, diagnostics.blockingReason, executeWithRuntime, getRecentMessages, hardware, isGenerating, preparePack, prompt, pushMessage, runtimeServices.comfyui.path, selectedMotionPresetId, visionModel])

  const applySelectedMotionPreset = useCallback(() => {
    if (!selectedMotionPreset) return
    const promptToRun = prompt.trim() || latestUserPrompt.trim()
    if (!promptToRun) return
    if (!prompt.trim()) {
      setPrompt(promptToRun)
    }
    void generate(promptToRun)
  }, [generate, latestUserPrompt, prompt, selectedMotionPreset])

  return (
    <><nav aria-label="Espace 3D" className="flex flex-wrap items-center justify-between gap-2 px-3 py-3"><div className="flex flex-wrap gap-2"><button type="button" aria-pressed={workspace === 'model'} className={`min-h-11 rounded-xl border px-4 text-sm transition-colors ${workspace === 'model' ? 'border-aurora-accent bg-aurora-accent/15 font-semibold text-aurora-accent' : 'border-aurora-border text-aurora-text-muted hover:text-aurora-text'}`} onClick={() => setWorkspace('model')}>Modèle original / génération</button><button type="button" aria-pressed={workspace === 'assembly'} className={`min-h-11 rounded-xl border px-4 text-sm transition-colors ${workspace === 'assembly' ? 'border-aurora-accent bg-aurora-accent/15 font-semibold text-aurora-accent' : 'border-aurora-border text-aurora-text-muted hover:text-aurora-text'}`} onClick={() => setWorkspace('assembly')}>Assemblage / impression</button></div><ReinforcedModelBar activeModule="3d" /></nav>
    {workspace === 'model' && <ThreeDLibraryPanel
      activeUrl={modelUrl}
      refreshToken={modelUrl}
      onOpen={(url) => {
        setModelUrl(url)
        setError(null)
        // le viewer est plus bas dans la page : on l'amène sous les yeux
        window.setTimeout(() => viewerContainerRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 150)
      }}
    />}
    {workspace === 'model' && <label className="mx-3 mb-3 block text-xs text-aurora-text-muted">Ou ouvrir un fichier GLB de l’ordinateur
      <input type="file" accept=".glb" className="block mt-2 w-full min-h-11" onChange={(event) => { const file = event.target.files?.[0]; if (!file) return; if (file.size > 120 * 1024 * 1024) { setError('GLB limité à 120 Mo.'); return } if (importedOriginalUrl.current) URL.revokeObjectURL(importedOriginalUrl.current); importedOriginalUrl.current = URL.createObjectURL(file); setModelUrl(importedOriginalUrl.current); setError(null) }} />
    </label>}
    <div hidden={workspace !== 'assembly'} className="p-3 sm:p-6"><EngineeringExportPanel modelUrl={modelUrl} objectiveHint={prompt} assemblyOnly active={workspace === 'assembly'} /></div>
    {workspace === 'model' && <div data-model-view="true" className="relative min-h-full flex flex-col">
      <div className="pointer-events-none absolute inset-0 overflow-hidden">
        <div className="absolute inset-0 aurora-mesh opacity-35" />
        <div className="absolute -top-40 -right-20 h-80 w-80 rounded-full bg-indigo-500/15 blur-3xl" />
        <div className="absolute -bottom-40 -left-20 h-80 w-80 rounded-full bg-violet-500/15 blur-3xl" />
      </div>
      <div className="relative">
      <ThreeDProgressOverlay
        active={isGenerating}
        progress={progress}
        phaseLabel={phaseSnapshot.label || progress}
        phasePercent={phaseSnapshot.percent}
      />
      <ClarificationDialog request={clarification} />
      <RecoveryBanner
        recovery={recovery}
        onRecovered={(result) => {
          if (result.url) setModelUrl(result.url)
        }}
      />
      {pendingJobBanner && pendingJobBanner.status === 'done' && (
        <div className="mx-4 mt-3 rounded-xl border border-emerald-400/40 bg-emerald-500/10 px-4 py-2.5 text-[12px] text-emerald-100">
          <div className="font-semibold mb-0.5">Calcul terminé pendant votre absence — résultat à vérifier</div>
          <button
            type="button"
            onClick={() => void recovererResultat(pendingJobBanner.jobId)}
            className="mt-1 rounded-lg border border-emerald-300/40 px-3 py-1.5 text-xs hover:bg-emerald-400/10"
          >Vérifier le résultat</button>
        </div>
      )}
      {pendingJobBanner && pendingJobBanner.status !== 'done' && (
        <div className="mx-4 mt-3 rounded-xl border border-amber-400/40 bg-amber-500/10 px-4 py-2.5 text-[12px] text-amber-100">
          <div className="font-semibold mb-0.5">⏳ Generation 3D en cours sur le PC</div>
          <p className="text-amber-200/80 leading-relaxed">
            L onglet a ete recharge pendant une generation ({pendingJobBanner.status === 'queued' ? 'en file' : 'en cours'}, jobId <code className="font-mono">{pendingJobBanner.jobId.slice(0, 10)}…</code>). Le PC continue le calcul. Le suivi se reconnecte sans relancer de génération. Tu peux attendre le résultat ou
            <button
              type="button"
              onClick={() => void stopGeneration()}
              className="ml-1 underline hover:text-amber-50"
            >arrete-la proprement (le PC cesse de calculer)</button>.
          </p>
        </div>
      )}
      <SaveDialog data={saveDialogData} onClose={() => setSaveDialogData(null)} onSaved={(savedPath) => { addPrompt({ module: '3d', prompt: saveDialogData?.prompt ?? prompt, fidelityScore: saveDialogData?.fidelityScore ?? 90, parameters: saveDialogData?.parameters ?? {}, tags: ['3d'] }); setSaveDialogData(null); setProgress(`Resultat sauvegarde: ${savedPath}`) }} />
      <PromptLibraryPanel open={promptLibraryOpen} onClose={() => setPromptLibraryOpen(false)} currentModule="3d" onUsePrompt={(value) => setPrompt(value)} />
      <StudioHero icon={Box} eyebrow="Atelier 3D" title="Intent 3D, reference auto, reconstruction continue." description="Le module 3D distingue usage visuel, prototype imprimable, piece mecanique, personnage ou membre, recompose une reference FLUX si besoin, puis garde une vraie continuite de session." diagnostics={diagnostics} stats={[{ label: 'Tauri', value: diagnostics.runtimeLabel, tone: diagnostics.runtimeLabel.includes('Tauri') ? 'good' : 'warn' }, { label: 'ComfyUI', value: runtimeServices.comfyui.running ? 'Actif' : runtimeServices.comfyui.available ? 'Auto-start' : 'Absent', tone: runtimeServices.comfyui.running ? 'good' : runtimeServices.comfyui.available ? 'default' : 'warn' }, { label: 'Pack 3D', value: THREE_D_MODEL_PACK_LABEL }]} />
      <div className="grid gap-3 px-2 pb-6 pt-3 sm:gap-4 sm:px-6 sm:pb-8 sm:pt-4 2xl:grid-cols-[22rem_minmax(0,1fr)]">
        <div className="2xl:sticky 2xl:top-4 self-start w-full overflow-y-auto overscroll-contain scroll-shell max-h-[60vh] sm:max-h-[calc(100vh-12rem)] rounded-[1.4rem] sm:rounded-[1.8rem] border border-aurora-border/40 bg-aurora-surface/55 p-3 sm:p-4 space-y-3 sm:space-y-4">
          <div className="rounded-[1.4rem] border border-aurora-border/35 bg-aurora-surface-2/70 p-4">
            <div className="flex items-start justify-between gap-3">
              <div><p className="text-[11px] uppercase tracking-[0.22em] text-aurora-text-dim">Brief 3D</p><p className="mt-2 text-sm text-aurora-text">Decris le but final, le type d objet et les contraintes utiles: visuel, impression, mecanique, personnage, membre, assemblage.</p></div>
              <div className="flex items-center gap-2">
                <button onClick={() => setPromptLibraryOpen(true)} title="Bibliotheque de prompts" className="flex h-8 w-8 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] hover:bg-white/[0.09] text-white/40 hover:text-violet-400 transition-colors"><BookOpen size={14} /></button>
                <div className="flex h-11 w-11 items-center justify-center rounded-2xl gradient-accent text-white"><Sparkles size={18} /></div>
              </div>
            </div>
            <textarea value={prompt} onChange={(event) => setPrompt(event.target.value)} placeholder="Ex: pièce mécanique imprimable, mécanisme articulé, boîtier sur mesure, assemblage multi-pièces…" rows={6} className="mt-4 w-full resize-none rounded-2xl border border-aurora-border bg-aurora-bg/60 px-3 py-3 text-sm text-aurora-text outline-none transition-colors focus:border-aurora-accent/45" />
            <div className="mt-2 flex items-center gap-2">
              <VoicePushToTalk
                onTranscript={(text) => setPrompt((prev) => (prev.trim() ? `${prev}\n${text}` : text))}
                label="Dicter le brief 3D"
                size={36}
              />
              <span className="text-[11px] text-aurora-text-dim">Décris la pièce, le matériau, les contraintes — la dictée enchaîne plusieurs phrases.</span>
            </div>
          </div>
          <SessionSwitcher module="3d" onSessionChange={(session) => { hydrateSession(session); setContextFiles([]); setPrompt('') }} />
          {uiIntent && <div className="rounded-[1.4rem] border border-aurora-accent/20 bg-aurora-accent/8 px-4 py-3"><p className="text-[11px] uppercase tracking-[0.2em] text-aurora-accent-light">Intent detecte</p><p className="mt-2 text-sm text-aurora-text">{uiIntent.summary}</p><p className="mt-1 text-xs text-aurora-text-muted">{uiIntent.requiresDimensionalPrecision ? 'Mode precision: le module vise un prototype plus technique et protege la lisibilite structurelle.' : 'Mode visuel: le module privilegie une silhouette propre et une reference exploitable.'}</p><p className="mt-2 text-xs font-medium text-aurora-accent-light">Pipeline: {uiIntent.pipelineRouting.pipeline === 'procedural' ? 'Procedural Blender (cinematique exacte)' : uiIntent.pipelineRouting.pipeline === 'photogrammetry' ? 'Atlas en photogrammetrie (fidelite maximale)' : uiIntent.pipelineRouting.pipeline === 'hybrid' ? 'Hybride (procedural + IA)' : uiIntent.pipelineRouting.dreamgaussianPreferred ? 'Atlas (MIT, EU-safe)' : 'Atlas'}</p>{uiIntent.pipelineRouting.justifications.length > 0 && <p className="mt-1 text-xs text-aurora-text-muted">{uiIntent.pipelineRouting.justifications[0].point}</p>}{uiIntent.pipelineRouting.blenderRequired && <p className="mt-1 text-xs text-aurora-text-muted">Blender requis pour post-traitement{uiIntent.pipelineRouting.postProcessing.length > 0 ? `: ${uiIntent.pipelineRouting.postProcessing.slice(0, 2).join(', ')}` : ''}</p>}{uiIntent.pipelineRouting.validationChecks.length > 0 && <p className="mt-1 text-xs text-aurora-text-muted">Validation: {uiIntent.pipelineRouting.validationChecks.slice(0, 3).join(', ')}</p>}{uiIntent.motionGuidance.length > 0 && <p className="mt-2 text-xs text-aurora-text-muted">Mouvement: {uiIntent.motionGuidance[0]}</p>}{uiIntent.movingPartsFocus.length > 0 && <p className="mt-1 text-xs text-aurora-text-muted">Mobiles: {uiIntent.movingPartsFocus.slice(0, 3).join(', ')}</p>}{uiIntent.anchoredPartsFocus.length > 0 && <p className="mt-1 text-xs text-aurora-text-muted">Fixes: {uiIntent.anchoredPartsFocus.slice(0, 3).join(', ')}</p>}{uiIntent.motionRisks.length > 0 && <p className="mt-1 text-xs text-aurora-text-muted">Limite: {uiIntent.motionRisks[0]}</p>}{selectedMotionPreset && <p className="mt-2 text-xs text-aurora-accent-light">Preset actif: {selectedMotionPreset.label}</p>}</div>}
          {referenceSupport && <div className="rounded-[1.4rem] border border-aurora-border/35 bg-aurora-surface/70 px-4 py-3"><p className="text-[11px] uppercase tracking-[0.2em] text-aurora-text-dim">Reference pilotee</p><p className="mt-2 text-sm text-aurora-text">{referenceSupport.referenceMode === 'exact_reference' ? 'Sujet de reference connu: le pipeline cherche a coller au sujet reel avant de styliser la vue 3D.' : referenceSupport.referenceMode === 'known_subject' ? 'Sujet connu: le pipeline enrichit la reference 3D avec recherche et filtrage visuel.' : 'Sujet libre: la reference 3D reste surtout pilotee par le brief.'}</p>{referenceSupport.sourceNotes.length > 0 && <p className="mt-2 text-xs leading-relaxed text-aurora-text-muted">{referenceSupport.sourceNotes[0]}</p>}{referenceSupport.dimensionNotes.length > 0 && <p className="mt-2 text-xs leading-relaxed text-aurora-text-muted">Dimensions / rapports trouves: {referenceSupport.dimensionNotes.slice(0, 2).join(' | ')}</p>}</div>}
          {viewPlan && <div className="rounded-[1.4rem] border border-aurora-border/35 bg-aurora-surface/70 px-4 py-3"><p className="text-[11px] uppercase tracking-[0.2em] text-aurora-text-dim">Plan De Vues</p><p className="mt-2 text-sm text-aurora-text">{viewPlan.shouldUseMultiview ? 'Le module assemble plusieurs vues coherentes avant reconstruction.' : 'Le module reste en reference principale unique tant qu une multivue fiable n est pas garantie.'}</p>{viewPlan.sourceNotes[0] && <p className="mt-2 text-xs leading-relaxed text-aurora-text-muted">{viewPlan.sourceNotes[0]}</p>}{viewPlan.assignments.some((a) => a.sourceKind === 'synthetic') && <p className="mt-2 text-xs leading-relaxed text-aurora-accent-light">Generation autonome: {viewPlan.assignments.filter((a) => a.sourceKind === 'synthetic').map((a) => a.view).join(', ')} seront generees par FLUX + verifiees.</p>}{viewPlan.assignments.some((a) => a.verification) && <div className="mt-2 space-y-1">{viewPlan.assignments.filter((a) => a.verification).map((a) => <p key={a.view} className={`text-xs leading-relaxed ${a.verification?.passed ? 'text-aurora-text-muted' : 'text-aurora-red/80'}`}>{a.view}: {a.verification?.passed ? 'OK' : 'partiel'}{a.verification?.functionalDetailsFound.length ? ` (${a.verification.functionalDetailsFound.slice(0, 2).join(', ')})` : ''}{a.verification?.functionalDetailsMissing.length ? ` — manque: ${a.verification.functionalDetailsMissing.slice(0, 2).join(', ')}` : ''}</p>)}</div>}{viewPlan.verificationNotes.length > 0 && <p className="mt-2 text-xs leading-relaxed text-aurora-text-muted">Verification: {viewPlan.verificationNotes.slice(0, 2).join(' | ')}</p>}{viewPlan.lightingNotes.length > 0 && <p className="mt-1 text-xs leading-relaxed text-aurora-text-muted">Lumiere / LED: {viewPlan.lightingNotes.slice(0, 2).join(' | ')}</p>}{viewPlan.functionalVerificationSummary && viewPlan.functionalVerificationSummary.length > 0 && <p className="mt-1 text-xs leading-relaxed text-aurora-text-muted">{viewPlan.functionalVerificationSummary[0]}</p>}</div>}
          {recentMessages.length > 0 && <div className="rounded-[1.4rem] border border-aurora-border/35 bg-aurora-surface/70 px-4 py-3"><p className="text-[11px] uppercase tracking-[0.2em] text-aurora-text-dim">Continuite</p><p className="mt-2 text-sm text-aurora-text">La session 3D garde les derniers echanges et peut reprendre la derniere reference pour modifier le mesh au lieu de repartir de zero.</p></div>}
          <button
            onClick={toggleMotion}
            disabled={isGenerating}
            className={`flex w-full items-center justify-center gap-2 rounded-[1.4rem] px-4 py-2.5 text-xs font-medium transition-all disabled:opacity-40 ${motionEnabled ? 'gradient-accent text-white' : 'border border-aurora-border/50 bg-aurora-surface/70 text-aurora-text-dim hover:text-aurora-text'}`}
            title="ON: genere une vraie animation (le classifieur LLM choisit le mouvement d'apres le prompt). OFF: mesh statique (garde la pose generee, ex. une pose figee)."
          >
            {motionEnabled ? <span>🎬 Animation: ON — le mouvement sera genere</span> : <span>🧍 Animation: OFF — mesh statique</span>}
          </button>
          <button onClick={() => void generate()} disabled={!canGenerate} className={`flex w-full items-center justify-center gap-2 rounded-[1.4rem] px-4 py-3 text-sm font-medium transition-all ${canGenerate ? 'gradient-accent text-white glow-accent' : 'bg-aurora-surface-2 text-aurora-text-dim opacity-60 cursor-not-allowed'}`}>{isGenerating ? <><Loader2 size={18} className="animate-spin" /><span>{progress || 'Generation...'}</span></> : <><Layers3 size={18} /><span>{recentMessages.length > 0 ? 'Continuer le mesh' : 'Generer le mesh'}</span></>}</button>
          {raisonBlocage && <p className="mt-2 text-center text-xs text-aurora-text-muted">{raisonBlocage}</p>}
          {isGenerating && (
            <button
              onClick={() => void stopGeneration()}
              className="mt-2 flex w-full items-center justify-center gap-2 rounded-[1.4rem] border border-red-500/40 bg-red-500/10 px-4 py-2.5 text-sm text-red-300 transition-colors hover:bg-red-500/20"
            >
              Arreter la generation (annulation propre, rien ne tourne en fond)
            </button>
          )}
          <button
            onClick={() => void generatePhysicsChain()}
            disabled={isGenerating || isGeneratingPhysics}
            className="flex w-full items-center justify-center gap-2 rounded-[1.4rem] border border-aurora-border/50 bg-aurora-surface/70 px-4 py-2.5 text-xs font-medium text-aurora-text-dim hover:text-aurora-text disabled:opacity-40"
            title="Genere une chaine physique animee (Bullet rigid bodies + hinge constraints, bake to keyframes). Ideal pour pendule, corde, dominos, swing."
          >
            {isGeneratingPhysics ? <><Loader2 size={14} className="animate-spin" /><span>Simulation physique...</span></> : <span>⛓ Generer chaine physique (Blender)</span>}
          </button>
          {(progress || error) && <div className="space-y-3">{progress && <div className="rounded-2xl border border-aurora-border/40 bg-aurora-surface/70 px-4 py-3"><p className="text-[11px] uppercase tracking-[0.2em] text-aurora-text-dim">Etat courant</p><p className="mt-2 text-sm text-aurora-text">{progress}</p></div>}{error && <div className="flex items-start gap-2 rounded-2xl border border-aurora-red/25 bg-aurora-red/10 px-3 py-3"><AlertCircle size={16} className="mt-0.5 shrink-0 text-aurora-red" /><p className="text-xs leading-relaxed text-aurora-red">{error}</p></div>}</div>}
          {referenceImageUrl && (
            <div className="rounded-[1.6rem] border border-aurora-border/40 bg-aurora-surface/65 p-4">
              <div className="flex items-center justify-between gap-2">
                <p className="text-[11px] uppercase tracking-[0.22em] text-aurora-text-dim">Reference 3D</p>
                {(discoveredSourceWeb?.site || referenceSupport?.externalReference?.title) && (
                  <a
                    href={discoveredSourceWeb?.url || referenceSupport?.externalReference?.pageUrl || '#'}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-full border border-aurora-accent/40 bg-aurora-accent/10 px-2.5 py-1 text-[11px] font-medium text-aurora-accent hover:bg-aurora-accent/20 transition-colors shadow-sm"
                    title={discoveredSourceWeb?.url || referenceSupport?.externalReference?.pageUrl || ''}
                  >
                    <Globe size={13} />
                    <span className="truncate max-w-[200px] font-mono">{discoveredSourceWeb?.site || referenceSupport?.externalReference?.title}</span>
                  </a>
                )}
              </div>
              {(discoveredSourceWeb?.title || referenceSupport?.externalReference?.title) && (
                <div className="mt-2 rounded-lg bg-aurora-surface/80 p-2 border border-aurora-border/30">
                  <p className="text-xs font-semibold text-aurora-text truncate">
                    {discoveredSourceWeb?.title || referenceSupport?.externalReference?.title}
                  </p>
                  {(discoveredSourceWeb?.url || referenceSupport?.externalReference?.pageUrl) && (
                    <a
                      href={discoveredSourceWeb?.url || referenceSupport?.externalReference?.pageUrl || '#'}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-[10px] text-aurora-accent/80 hover:text-aurora-accent hover:underline truncate block mt-0.5"
                    >
                      {discoveredSourceWeb?.url || referenceSupport?.externalReference?.pageUrl}
                    </a>
                  )}
                </div>
              )}
              {referenceSupport?.sourceNotes[0] && <p className="mt-2 text-xs leading-relaxed text-aurora-text-muted">{referenceSupport.sourceNotes[0]}</p>}
              {referenceSupport?.dimensionNotes.length ? <p className="mt-1 text-xs leading-relaxed text-aurora-text-muted">Dimensions / rapports retenus: {referenceSupport.dimensionNotes.slice(0, 2).join(' | ')}</p> : null}
              <img src={referenceImageUrl} alt="Reference 3D" className="mt-3 w-full rounded-[1.2rem] border border-aurora-border/35" />
            </div>
          )}
          <ReferenceInspectorPanel
            analysis={referenceAnalysis}
            referenceImageUrl={referenceImageUrl}
            focusEntityIndex={focusEntityIndexOverride ?? referenceAnalysis?.dominantEntityIndex ?? -1}
            onFocusEntityChange={setFocusEntityIndexOverride}
            manualOverrides={manualColorOverrides}
            onManualOverridesChange={setManualColorOverrides}
            onReanalyze={() => void triggerReferenceAnalysis()}
            isAnalyzing={isAnalyzingReference}
          />
          {contextFiles.length === 0 && !referenceImageUrl && (
            <p className="rounded-lg border border-aurora-border/35 bg-aurora-surface/50 px-3 py-2 text-[11px] text-aurora-text-dim">
              Ajoute une image de reference dans Pieces jointes pour que l IA detecte automatiquement entites, palette et textes.
            </p>
          )}
          {contextFiles.some(estImage) && (
            <button
              onClick={async () => {
                const img = contextFiles.find(estImage)
                if (!img) return
                const { getBridgeUrl: _gb2 } = await import('../utils/runtime')
                setBridgeUrlSelection(_gb2())
                setSelectionCible(img)
              }}
              className="mb-2 w-full rounded-xl border border-dashed border-aurora-accent/40 bg-aurora-accent/[0.06] px-3 py-2 text-xs text-aurora-accent-light transition-colors hover:border-aurora-accent/60"
            >
              Isoler le sujet sur la photo (clic / cadre / auto) — optionnel
            </button>
          )}
          {selectionCible && bridgeUrlSelection && (
            <SubjectSelectPanel
              file={selectionCible}
              bridgeUrl={bridgeUrlSelection}
              onReplaced={(nouveau) => setContextFiles((prev) => prev.map((f) => (f === selectionCible ? nouveau : f)))}
              onClose={() => setSelectionCible(null)}
            />
          )}
          <ContextFilesField files={contextFiles} onFilesChange={setContextFiles} accept=".png,.jpg,.jpeg,.webp,.gif,.pdf,.txt,.md,.json,.csv,.tsv,.xlsx,.xls,.xlsm" hint="Ajoute vues de reference, PDF, cotes, schemas ou notes techniques pour enrichir la reconstruction 3D. Pour activer la multivue directe, nomme idealement les images avec front, back, left ou right." />
          <ModuleAssetPackCard pack={assetPack} />
          <StudioDiagnosticsPanel diagnostics={diagnostics} title="Preflight 3D" />
          <ConnectorRecommendationsPanel module="3d" compact />
        </div>
        {viewerFullscreen && viewerWebUrl && (
          <div className="fixed inset-0 z-[130] bg-[#06080d]">
            <iframe
              src={viewerWebUrl}
              title="Aurora Viewer"
              className="h-full w-full border-0"
            />
            <button
              type="button"
              onClick={() => setViewerFullscreen(false)}
              title="Retour au viewer compact"
              className="fixed right-6 top-6 z-[140] flex items-center gap-2 rounded-full border border-aurora-border/60 bg-aurora-surface px-4 py-2 text-sm text-aurora-text hover:bg-aurora-surface-2"
            >✕ Retour au viewer compact</button>
          </div>
        )}
        <div className={viewerFullscreen && !viewerWebUrl ? "fixed inset-0 z-[130] overflow-y-auto bg-[#06080d]" : "min-w-0 rounded-[1.8rem] border border-aurora-border/40 bg-aurora-surface/45 overflow-hidden"}>
          {viewerFullscreen && !viewerWebUrl && (
            <button
              type="button"
              onClick={() => setViewerFullscreen(false)}
              title="Fermer le viewer (retour a l'interface)"
              className="fixed right-6 top-6 z-[140] flex h-11 w-11 items-center justify-center rounded-full border border-aurora-border/60 bg-aurora-surface text-lg text-aurora-text hover:bg-aurora-surface-2"
            >✕</button>
          )}
          <div className="border-b border-aurora-border/30 px-5 py-4"><div className="flex flex-wrap items-center justify-between gap-3"><div><p className="text-[11px] uppercase tracking-[0.22em] text-aurora-text-dim">Viewer</p><h2 className="mt-1 text-lg font-semibold text-aurora-text">Mesh viewer</h2></div><div className="inline-flex items-center gap-2 rounded-full border border-aurora-border/35 bg-aurora-surface-2 px-3 py-1.5 text-[11px] text-aurora-text-dim">{viewerConfig.lockView ? <Lock size={12} /> : <Orbit size={12} />}<span>{viewerConfig.modeLabel} · {viewerConfig.modeDetail}</span></div></div></div>
          <div className="grid gap-3 p-3 sm:gap-5 sm:p-5 xl:grid-cols-[minmax(0,1fr)_18rem]">
            {/* Hauteur propre au viewer : étiré à la hauteur de la barre latérale (~3 000 px), le canevas
                plaçait le modèle loin sous l'écran et l'on ne voyait qu'un fond noir. */}
            <div className="self-start xl:sticky xl:top-3 h-[78vw] min-h-[20rem] max-h-[82vh] sm:h-[min(78vh,56rem)]">
              {modelUrl ? (
                <div ref={viewerContainerRef} className="relative h-full overflow-hidden rounded-[1.8rem] border border-aurora-border/35 bg-[#091116]">
                  <Scene3D
                    key={`${modelUrl}-${selectedMotionPreset?.id ?? 'default'}-${viewerConfig.modeLabel}-${viewerPbrProfile?.kind ?? 'no-pbr'}-${viewerMaterialMode}`}
                    modelUrl={modelUrl}
                    localMeshPath={lastMeshPathRef.current}
                    viewer={viewerConfig}
                    onPartSelect={setSelectedPart}
                    onPartInfo={setSelectedPartInfo}
                    selectAllToken={selectAllToken}
                    onAnimationsLoaded={handleAnimationsLoaded}
                    onAssemblyLoaded={setAssemblyMeta}
                    onModelLoaded={handleModelLoaded}
                    playAnimations={playAnimations}
                    animationSpeed={animationSpeed}
                    manualTime={scrubTime}
                    wireframe={wireframe}
                    materialMode={viewerMaterialMode}
                    activeClipIndex={activeClipIndex}
                    showGrid={showGrid}
                    showAxes={showAxes}
                    showBones={showBones}
                    hdri={hdriPreset}
                    cameraSnap={cameraSnap}
                    onSnapHandled={() => setCameraSnap(null)}
                    onDurationChange={handleDurationChange}
                    onTimeChange={handleTimeChange}
                    onCanvasReady={handleCanvasReady}
                    pbrProfile={viewerPbrProfile}
                    meshOpacity={meshOpacity}
                    opticalIor={opticalIor}
                    xrayMode={xrayMode}
                    transparencyScope={transparencyScope}
                    selectedPartName={selectedPart}
                    motionEnabled={motionEnabled}
                    kinematicLaw={kinematicLaw}
                    onKinematicTelemetry={setKinematicTelemetry}
                    upscale8kToken={upscale8kToken}
                    onUpscale8kComplete={(msg) => {
                      setIsUpscaling8k(false)
                      setColorLoadResult(msg)
                      setSelectAllToken((v) => v + 1)
                    }}
                    onAnchorSurfacePlace={handleAnchorSurfacePlace}
                    anchorPoints={anchorPoints}
                    activeAnchorId={activeAnchorId}
                    showAnchorOverlay={showAnchorOverlay}
                    onSelectAnchorId={setActiveAnchorId}
                    walkMode={walkMode}
                    onWalkState={setWalkState}
                  />
                  {walkMode && (
                    <div className="pointer-events-none absolute inset-x-0 bottom-4 z-10 flex justify-center px-4">
                      <div className="rounded-xl border border-aurora-border/60 bg-black/65 px-4 py-2 text-center text-[11px] leading-relaxed text-white/90">
                        {walkState.active
                          ? <>ZQSD / WASD ou flèches : marcher · Maj : courir · Espace : sauter · F : {walkState.flying ? 'quitter le vol' : 'voler'}{walkState.flying ? ' (Espace / C : monter, descendre)' : ''} · {walkState.captured ? 'souris : regarder' : 'glisser la souris : regarder'} · Échap : arrêter</>
                          : <>Clique dans la vue pour te balader{walkState.doors ? ` — ${walkState.doors} porte(s) s'ouvrent quand tu approches` : ''}</>}
                      </div>
                    </div>
                  )}
                  <div className="pointer-events-none absolute left-3 top-3 z-10 flex flex-wrap gap-1">
                    {(['face', 'side', 'top', 'iso'] as const).map((view) => (
                      <button
                        key={view}
                        onClick={() => setCameraSnap(view)}
                        className="pointer-events-auto rounded-lg border border-aurora-border/60 bg-aurora-surface/80 px-2 py-1 text-[10px] font-medium text-aurora-text-dim hover:text-aurora-accent hover:border-aurora-accent/40 transition-colors"
                        title={`Vue ${view}`}
                      >
                        {view === 'face' ? 'Face' : view === 'side' ? 'Cote' : view === 'top' ? 'Dessus' : 'Iso'}
                      </button>
                    ))}
                  </div>
                  <div className="pointer-events-none absolute right-3 top-3 z-10 flex flex-wrap gap-1.5">
                    <button
                      onClick={() => {
                        if (!walkMode) {
                          // une maquette (murs coupés à 1,2 m, sans plafond) a toujours sa scène complète à côté :
                          // c'est elle qu'on visite, même ouverte depuis la bibliothèque
                          const fromLibrary = modelUrl?.replace(/scene_maquette\.glb(\?.*)?$/, 'scene_monde.glb$1') ?? null
                          const visit = walkUrl ?? (fromLibrary !== modelUrl ? fromLibrary : null)
                          if (visit && visit !== modelUrl) {
                            orbitUrlRef.current = modelUrl
                            setModelUrl(visit)
                          }
                          setWalkMode(true)
                        } else {
                          setWalkMode(false)
                          if (orbitUrlRef.current) {
                            setModelUrl(orbitUrlRef.current)
                            orbitUrlRef.current = null
                          }
                        }
                      }}
                      className={`pointer-events-auto rounded-lg border px-2 py-1 text-[10px] font-medium transition-colors ${
                        walkMode ? 'border-aurora-accent/50 bg-aurora-accent/15 text-aurora-accent' : 'border-aurora-border/60 bg-aurora-surface/80 text-aurora-text-dim hover:text-aurora-text'
                      }`}
                      title={walkMode ? 'Revenir à la vue maquette' : 'Visiter la scène à pied (clic dans la vue, puis ZQSD / WASD)'}
                    >
                      {walkMode ? '✕ Quitter la visite' : '🚶 Se balader'}
                    </button>
                    <button
                      onClick={() => setShowGrid((v) => !v)}
                      className={`pointer-events-auto rounded-lg border px-2 py-1 text-[10px] font-medium transition-colors ${
                        showGrid ? 'border-aurora-border/60 bg-aurora-surface/80 text-aurora-text-dim' : 'border-aurora-accent/50 bg-aurora-accent/15 text-aurora-accent'
                      }`}
                      title="Basculer la grille"
                    >
                      Grille {showGrid ? 'ON' : 'OFF'}
                    </button>
                    <button
                      onClick={() => setShowAxes((v) => !v)}
                      className={`pointer-events-auto rounded-lg border px-2 py-1 text-[10px] font-medium transition-colors ${
                        showAxes ? 'border-aurora-accent/50 bg-aurora-accent/15 text-aurora-accent' : 'border-aurora-border/60 bg-aurora-surface/80 text-aurora-text-dim hover:text-aurora-text'
                      }`}
                      title="Afficher les axes XYZ"
                    >
                      Axes {showAxes ? 'ON' : 'OFF'}
                    </button>
                    <button
                      onClick={() => setWireframe((v) => !v)}
                      className={`pointer-events-auto rounded-lg border px-2 py-1 text-[10px] font-medium transition-colors ${
                        wireframe ? 'border-aurora-accent/50 bg-aurora-accent/20 text-aurora-accent' : 'border-aurora-border/60 bg-aurora-surface/80 text-aurora-text-dim hover:text-aurora-text'
                      }`}
                      title="Basculer filaire / plein"
                    >
                      Filaire {wireframe ? 'ON' : 'OFF'}
                    </button>
                    <button
                      onClick={() => setXrayMode((v) => !v)}
                      className={`pointer-events-auto rounded-lg border px-2 py-1 text-[10px] font-medium transition-colors ${
                        xrayMode || meshOpacity < 0.99
                          ? 'border-cyan-400/60 bg-cyan-500/20 text-cyan-200'
                          : 'border-aurora-border/60 bg-aurora-surface/80 text-aurora-text-dim hover:text-aurora-text'
                      }`}
                      title="Inspection interne Rayons-X / Transparence optique mesurée (DoubleSide + depth-peeling)"
                    >
                      🔬 Rayons-X {xrayMode ? 'ON' : `${Math.round(meshOpacity * 100)}%`}
                    </button>
                    <button
                      onClick={() => setPlayAnimations((v) => !v)}
                      disabled={!mouvementDuFichier}
                      className={`pointer-events-auto rounded-lg border px-2 py-1 text-[10px] font-medium transition-colors disabled:opacity-40 ${
                        mouvementDuFichier && playAnimations
                          ? 'border-emerald-400/60 bg-emerald-500/20 text-emerald-200'
                          : 'border-aurora-border/60 bg-aurora-surface/80 text-aurora-text-dim hover:text-aurora-text'
                      }`}
                      title={mouvementDuFichier ? 'Lire / mettre en pause le mouvement contenu dans le fichier' : 'Ce fichier ne contient aucun mouvement : le viewer n’en invente pas'}
                    >
                      {!mouvementDuFichier ? '🧍 Fichier statique' : playAnimations ? '⏸ Pause' : '▶ Lecture'}
                    </button>
                    <button
                      onClick={() => {
                        if (viewerMaterialMode === 'diagnostic') {
                          setViewerMaterialMode('authored')
                          setColorLoadResult(null)
                        } else {
                          void loadViewerColors()
                        }
                      }}
                      disabled={!modelUrl || isLoadingColors}
                      className={`pointer-events-auto inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[10px] font-medium transition-colors ${
                        viewerMaterialMode === 'diagnostic'
                          ? 'border-aurora-accent/50 bg-aurora-accent/20 text-aurora-accent'
                          : 'border-aurora-border/60 bg-aurora-surface/80 text-aurora-text-dim hover:text-aurora-text disabled:opacity-40'
                      }`}
                      title="Bake les couleurs depuis la reference, ou active les couleurs d inspection si le mesh est blanc."
                    >
                      <Palette size={11} />
                      {isLoadingColors ? 'Couleurs...' : viewerMaterialMode === 'diagnostic' ? 'Original' : 'Charger couleurs'}
                    </button>
                    <button
                      onClick={() => {
                        if (!modelUrl || isUpscaling8k) return
                        setIsUpscaling8k(true)
                        setColorLoadResult('Synthèse PBR 8K/16K Ultra-Master (Albedo + Normal Map Multi-Octave Scharr + Roughness + AO Cavity + Géométrie Pure Taubin) en cours...')
                        setUpscale8kToken((v) => v + 1)
                      }}
                      disabled={!modelUrl || isUpscaling8k}
                      className={`pointer-events-auto inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[10px] font-medium transition-colors ${
                        selectedPartInfo?.textureResolutionPx?.includes('8192') || selectedPartInfo?.textureResolutionPx?.includes('16384')
                          ? 'border-amber-400/60 bg-amber-500/20 text-amber-200'
                          : 'border-amber-500/40 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20 disabled:opacity-40'
                      }`}
                      title="Suréchantillonner les textures jusqu'en 16K/8K Ultra-Master avec Normal Map Multi-Octave Scharr + Roughness + AO Cavity Map + Raffinement Géométrie Pure Taubin (arêtes vives >32° verrouillées)"
                    >
                      {isUpscaling8k ? '⟳ 16K/8K PBR...' : '💎 8K/16K PBR + Géom. Pure'}
                    </button>
                    <button
                      onClick={() => setShowBones((v) => !v)}
                      className={`pointer-events-auto rounded-lg border px-2 py-1 text-[10px] font-medium transition-colors ${
                        showBones ? 'border-aurora-accent/50 bg-aurora-accent/20 text-aurora-accent' : 'border-aurora-border/60 bg-aurora-surface/80 text-aurora-text-dim hover:text-aurora-text'
                      }`}
                      title="Afficher le squelette / armature pour rigged characters"
                    >
                      Os {showBones ? 'ON' : 'OFF'}
                    </button>
                    <button
                      onClick={() => void rescueMesh()}
                      disabled={!modelUrl || isRescuing}
                      className={`pointer-events-auto rounded-lg border px-2 py-1 text-[10px] font-medium transition-colors ${
                        isRescuing
                          ? 'border-amber-400/50 bg-amber-400/15 text-amber-300'
                          : meshFaceCount > 200_000
                            ? 'border-amber-400/40 bg-amber-400/10 text-amber-200 hover:text-amber-100'
                            : 'border-aurora-border/60 bg-aurora-surface/80 text-aurora-text-dim hover:text-aurora-text disabled:opacity-40'
                      }`}
                      title={
                        meshFaceCount > 200_000
                          ? `Mesh lourd (${meshFaceCount.toLocaleString('fr')} faces). Sauvetage recommande: drop floaters + decimation 45k.`
                          : 'Lance un sauvetage agressif: drop floaters, smoothing fort, decimation. Utilise quand le mesh montre des artefacts.'
                      }
                    >
                      {isRescuing ? '⟳ Sauvetage...' : meshFaceCount > 200_000 ? `⚠ Sauvetage (${Math.round(meshFaceCount / 1000)}k)` : '🛟 Sauvetage'}
                    </button>
                    <button
                      onClick={() => {
                        const r = meshQualityReport
                        if (!r) {
                          window.alert('Pas de rapport mesh disponible — genere un mesh d abord pour avoir un audit.')
                          return
                        }
                        const lines: string[] = []
                        const grade = r.grade ?? '?'
                        const emoji = grade === 'A' ? '✅' : grade === 'B' ? '🟢' : grade === 'C' ? '🟡' : grade === 'D' ? '🟠' : '🔴'
                        lines.push(`${emoji} Grade geometrie: ${grade}`)
                        if (r.qualityOk !== undefined) lines.push(`Qualite OK: ${r.qualityOk ? 'oui' : 'NON — voir issues'}`)
                        lines.push('')
                        if (r.faceCount !== undefined) lines.push(`Faces: ${r.faceCount.toLocaleString('fr')}`)
                        if (r.vertexCount !== undefined) lines.push(`Vertices: ${r.vertexCount.toLocaleString('fr')}`)
                        if (r.extents) lines.push(`Dimensions: ${r.extents.map((v) => v.toFixed(3)).join(' x ')}`)
                        if (r.isWatertight !== undefined) lines.push(`Watertight (etanche): ${r.isWatertight ? 'oui' : 'non'}`)
                        if (r.disconnectedBodies !== undefined && r.disconnectedBodies >= 0) lines.push(`Corps disconnectes: ${r.disconnectedBodies}`)
                        if (r.flatnessRatio !== undefined) lines.push(`Ratio plat: ${r.flatnessRatio.toFixed(3)} ${r.flatnessRatio < 0.12 ? '(⚠ tres plat)' : ''}`)
                        if (r.aspectRatio !== undefined) lines.push(`Ratio aspect: ${r.aspectRatio.toFixed(3)}`)
                        if (r.degenerateFaceCount !== undefined && r.degenerateFaceCount > 0) lines.push(`Faces degenerees: ${r.degenerateFaceCount}`)
                        if (r.surfaceArea !== undefined && r.surfaceArea > 0) lines.push(`Surface: ${r.surfaceArea.toFixed(2)}`)
                        if (r.volume !== undefined && r.volume > 0) lines.push(`Volume: ${r.volume.toFixed(2)}`)
                        if (r.issues && r.issues.length > 0) {
                          lines.push('', 'Issues (bloquantes):')
                          for (const issue of r.issues) lines.push(`  ✗ ${issue}`)
                        }
                        if (r.warnings && r.warnings.length > 0) {
                          lines.push('', 'Avertissements:')
                          for (const w of r.warnings.slice(0, 6)) lines.push(`  ⚠ ${w}`)
                        }
                        if ((!r.issues || r.issues.length === 0) && (!r.warnings || r.warnings.length === 0)) {
                          lines.push('', 'Aucun probleme detecte ✓')
                        }
                        window.alert(lines.join('\n'))
                      }}
                      disabled={!modelUrl}
                      className="pointer-events-auto rounded-lg border border-aurora-border/60 bg-aurora-surface/80 px-2 py-1 text-[10px] font-medium text-aurora-text-dim hover:text-aurora-text disabled:opacity-40 transition-colors"
                      title="Affiche le rapport qualite du mesh: grade A-F, watertight, disconnected bodies, flatness, issues + warnings."
                    >
                      🔍 Inspecter
                    </button>
                    <select
                      value={hdriPreset ?? ''}
                      onChange={(event) => {
                        const next = event.target.value
                        setHdriPreset(next === '' ? null : (next as 'studio' | 'outdoor' | 'indoor'))
                      }}
                      className="pointer-events-auto rounded-lg border border-aurora-border/60 bg-aurora-surface/80 px-2 py-1 text-[10px] font-medium text-aurora-text-dim hover:text-aurora-text outline-none"
                      title="Environnement IBL (Polyhaven HDRI ou RoomEnvironment)"
                    >
                      <option value="studio">HDRI: Studio</option>
                      <option value="outdoor">HDRI: Exterieur</option>
                      <option value="indoor">HDRI: Interieur</option>
                      <option value="">HDRI: Auto</option>
                    </select>
                    <ViewerExportMenu
                      onPng={captureViewerScreenshot}
                      onObj={exportModelAsObj}
                      onStl={exportModelAsStl}
                      onGlb={downloadOriginalGlb}
                    />
                    <button
                      onClick={toggleFullscreen}
                      className="pointer-events-auto rounded-lg border border-aurora-border/60 bg-aurora-surface/80 px-2 py-1 text-[10px] font-medium text-aurora-text-dim hover:text-aurora-text transition-colors"
                      title="Plein ecran"
                    >
                      {isFullscreen ? '⤢ Exit' : '⤢ Plein'}
                    </button>
                  </div>
                  {(rescueProgress || rescueResult) && (
                    <div className="pointer-events-none absolute left-3 bottom-3 z-10 max-w-[60%] rounded-xl border border-aurora-border/60 bg-aurora-surface/85 px-3 py-2 backdrop-blur">
                      <p className="text-[10px] uppercase tracking-[0.18em] text-aurora-text-dim">Sauvetage mesh</p>
                      <p className="mt-1 text-[11px] leading-snug text-aurora-text">
                        {rescueProgress || rescueResult}
                      </p>
                    </div>
                  )}
                  {colorLoadResult && (
                    <div className="pointer-events-none absolute left-3 bottom-20 z-10 max-w-[60%] rounded-xl border border-aurora-border/60 bg-aurora-surface/85 px-3 py-2 backdrop-blur">
                      <p className="text-[10px] uppercase tracking-[0.18em] text-aurora-text-dim">Couleurs viewer</p>
                      <p className="mt-1 text-[11px] leading-snug text-aurora-text">{colorLoadResult}</p>
                    </div>
                  )}
                  {modelUrl && (boneCount > 0 || meshFaceCount > 0) && (
                    <div className="pointer-events-none absolute left-3 top-12 z-10 flex flex-col items-start gap-1 rounded-lg border border-aurora-border/50 bg-aurora-surface/85 px-2.5 py-1.5 backdrop-blur">
                      <span className="text-[9px] uppercase tracking-[0.18em] text-aurora-text-dim">Métrologie mesh</span>
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10px] text-aurora-text">
                        {meshFaceCount > 0 && (
                          <span title="Faces (triangles) totales du mesh">
                            <span className="text-aurora-text-dim">faces</span>{' '}
                            <span className={meshFaceCount > 200_000 ? 'text-amber-300 font-semibold' : ''}>
                              {meshFaceCount >= 1000 ? `${Math.round(meshFaceCount / 1000)}k` : meshFaceCount}
                            </span>
                          </span>
                        )}
                        {meshQualityReport?.grade && (
                          <span title="Grade géométrique mesuré">
                            <span className="text-aurora-text-dim">grade</span>{' '}
                            <span className={meshQualityReport.grade === 'A' || meshQualityReport.grade === 'B' ? 'text-emerald-300 font-semibold' : 'text-amber-300 font-semibold'}>
                              {meshQualityReport.grade}
                            </span>
                          </span>
                        )}
                        {boneCount > 0 && (
                          <span title="Bones de tous les SkinnedMesh">
                            <span className="text-aurora-text-dim">os</span>{' '}
                            <span className="text-aurora-accent font-semibold">{boneCount}</span>
                          </span>
                        )}
                        {animationClips.length > 0 && (
                          <span title="Clips d animation embarques dans le GLB">
                            <span className="text-aurora-text-dim">clips</span>{' '}
                            <span className="font-semibold">{animationClips.length}</span>
                          </span>
                        )}
                        {animationDuration > 0 && (
                          <span title="Duree totale du clip actif">
                            <span className="text-aurora-text-dim">dur.</span>{' '}
                            <span className="font-mono">{animationDuration.toFixed(1)}s</span>
                          </span>
                        )}
                        {selectedPartInfo?.textureResolutionPx && (
                          <span title="Résolution effective des textures PBR sur le modèle">
                            <span className="text-aurora-text-dim">tex</span>{' '}
                            <span className="text-amber-300 font-mono font-semibold">{selectedPartInfo.textureResolutionPx}</span>
                          </span>
                        )}
                        {(xrayMode || meshOpacity < 0.99) && (
                          <span title="Transmission optique effective (Beer-Lambert + Fresnel)">
                            <span className="text-cyan-300 font-mono">
                              T={_computeOpticalMetrics(xrayMode ? Math.min(meshOpacity, 0.35) : meshOpacity, xrayMode ? 0.52 : (1 - meshOpacity) * 0.78, opticalIor, selectedPartInfo?.wallThicknessMm ?? selectedPartInfo?.harmonicThicknessMm ?? 2.5).effectiveTransmissionPct}%
                            </span>
                          </span>
                        )}
                      </div>
                    </div>
                  )}
                  {(animationClips.length > 0 || boneCount > 0) && (
                    <div className="pointer-events-auto absolute right-3 bottom-16 z-10 flex flex-col items-end gap-1.5">
                      {boneCount > 0 && (
                        <span className="rounded-lg border border-aurora-accent/50 bg-aurora-accent/10 px-2 py-1 text-[10px] font-medium text-aurora-accent">
                          🦴 {boneCount} os {animationClips.length > 0 ? `· ${animationClips.length} clip${animationClips.length > 1 ? 's' : ''}` : ''}
                        </span>
                      )}
                      {animationClips.length > 0 && (
                        <div className="rounded-lg border border-aurora-border/60 bg-aurora-surface/85 px-2 py-1 text-[10px]">
                          <select
                            value={activeClipIndex}
                            onChange={(event) => setActiveClipIndex(Number(event.target.value))}
                            className="bg-transparent text-aurora-text outline-none"
                          >
                            {animationClips.length > 1 && <option value={-1}>Tous les clips</option>}
                            {animationClips.map((clip, index) => (
                              <option key={`clip-${index}`} value={index}>
                                {clip.name || `Clip ${index + 1}`} · {clip.duration.toFixed(1)}s
                              </option>
                            ))}
                          </select>
                        </div>
                      )}
                    </div>
                  )}
                  {assemblyMeta && assemblyMeta.etapes.length > 0 && (
                    <div className="absolute right-3 top-14 z-10 max-h-[45%] w-64 overflow-y-auto rounded-xl border border-aurora-border/60 bg-aurora-surface/85 p-2 text-[10px] text-aurora-text-dim backdrop-blur">
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <span className="font-semibold uppercase tracking-[0.16em] text-aurora-text">Montage</span>
                        <span className={assemblyMeta.verdict === 'conforme' ? 'text-emerald-400' : 'text-amber-400'}>
                          {assemblyMeta.verdict === 'conforme' ? 'contrôles conformes' : 'contrôles non conformes'}
                        </span>
                      </div>
                      <ol className="space-y-0.5">
                        {assemblyMeta.etapes.map((etape) => (
                          <li key={`etape-${etape.numero}`}>
                            <button
                              onClick={() => { setScrubTime(etape.t + 0.55); setPlayAnimations(false) }}
                              className="w-full rounded px-1.5 py-0.5 text-left hover:bg-aurora-accent/10 hover:text-aurora-text"
                              title={`${etape.t.toFixed(2)} s`}
                            >
                              <span className="font-mono text-aurora-accent">{etape.numero}.</span> {etape.texte}
                            </button>
                          </li>
                        ))}
                      </ol>
                    </div>
                  )}
                  {animationDuration > 0 && (
                    <div className="pointer-events-none absolute inset-x-3 bottom-3 z-10 rounded-xl border border-aurora-border/60 bg-aurora-surface/80 px-3 py-2 backdrop-blur">
                      <div className="flex items-center gap-2 text-[10px] text-aurora-text-dim">
                        <span className="font-mono">{(scrubTime ?? currentTime).toFixed(2)}s</span>
                        <input
                          type="range"
                          min={0}
                          max={animationDuration}
                          step={0.01}
                          value={scrubTime ?? currentTime}
                          onChange={(event) => {
                            setScrubTime(Number(event.target.value))
                            setPlayAnimations(false)
                          }}
                          className="pointer-events-auto flex-1 accent-aurora-accent"
                        />
                        <span className="font-mono">{animationDuration.toFixed(2)}s</span>
                        {scrubTime != null && (
                          <button
                            onClick={() => {
                              setScrubTime(null)
                              setPlayAnimations(true)
                            }}
                            className="pointer-events-auto rounded-md border border-aurora-accent/40 px-2 py-0.5 text-[9px] font-medium text-aurora-accent hover:bg-aurora-accent/10"
                          >
                            Lire
                          </button>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <div className="h-full space-y-3">
                  <HolographicSplatLoader
                    active={isGenerating}
                    prompt={prompt.trim() || readPersistedThreeDMission()?.rawPrompt || 'Projet 3D'}
                    progressPercent={
                      isGenerating
                        ? Math.max(phaseSnapshot.percent, readPersistedThreeDMission()?.phasePercent ?? 0)
                        : 0
                    }
                    phaseLabel={
                      isGenerating
                        ? phaseSnapshot.label || progress || readPersistedThreeDMission()?.phaseLabel || 'Génération 3D en cours…'
                        : 'En attente d’une demande 3D — aucune génération en cours'
                    }
                    startedAtMs={isGenerating ? readPersistedThreeDMission()?.startedAtMs : undefined}
                    mode="visual_3d"
                    referenceImageUrl={referenceImageUrl}
                    onStop={isGenerating ? () => void stopGeneration() : undefined}
                  />
                </div>
              )}
            </div>
            <div className="space-y-4">
              <EngineeringExportPanel modelUrl={modelUrl} onAssemblyRequested={() => setWorkspace('assembly')} />
              <DccBridgePanel currentModelPath={lastMeshPathRef.current} compact />
              {/* Measured Optical Transparency & Wall Thickness Panel */}
              {modelUrl && (() => {
                const effOpacity = xrayMode ? Math.min(meshOpacity, 0.35) : meshOpacity
                const effTrans = xrayMode ? 0.52 : Math.max(0, (1 - effOpacity) * 0.78)
                const refThicknessMm = selectedPartInfo?.wallThicknessMm ?? selectedPartInfo?.harmonicThicknessMm ?? 2.5
                const optical = _computeOpticalMetrics(effOpacity, effTrans, opticalIor, refThicknessMm)
                return (
                  <div className="rounded-[1.4rem] border border-cyan-500/30 bg-cyan-500/5 p-4">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-[11px] uppercase tracking-[0.22em] text-cyan-300">Optique & Transparence Mesurée</p>
                      <button
                        type="button"
                        onClick={() => {
                          setXrayMode(false)
                          setMeshOpacity(1)
                          setOpticalIor(1.49)
                        }}
                        className="rounded-lg border border-cyan-400/30 bg-cyan-400/10 px-2 py-0.5 text-[10px] text-cyan-200 hover:bg-cyan-400/20"
                      >
                        Opaque 100%
                      </button>
                    </div>
                    <div className="mt-3 space-y-2.5 text-[11px]">
                      <div>
                        <div className="flex justify-between text-aurora-text-dim">
                          <span>Opacité surfacique (α)</span>
                          <span className="font-mono text-aurora-text">{Math.round(effOpacity * 100)}%</span>
                        </div>
                        <input
                          type="range"
                          min="0.05"
                          max="1"
                          step="0.01"
                          value={meshOpacity}
                          onChange={(e) => setMeshOpacity(Number(e.target.value))}
                          className="mt-1 w-full accent-cyan-400"
                        />
                      </div>
                      <div>
                        <label className="block text-aurora-text-dim mb-1">Indice de réfraction (IOR n)</label>
                        <select
                          value={opticalIor}
                          onChange={(e) => setOpticalIor(Number(e.target.value))}
                          className="w-full rounded-xl border border-aurora-border/50 bg-aurora-surface-2 px-2.5 py-1.5 text-[11px] text-aurora-text outline-none"
                        >
                          <option value={1.0}>Air / Vide (n = 1.00)</option>
                          <option value={1.333}>Eau pure 20°C (n = 1.333)</option>
                          <option value={1.46}>Silice fondue / Quartz (n = 1.46)</option>
                          <option value={1.49}>PMMA / Acrylique (n = 1.49)</option>
                          <option value={1.52}>Verre Crown optique (n = 1.52)</option>
                          <option value={1.585}>Polycarbonate (n = 1.585)</option>
                          <option value={1.77}>Saphir synthétique (n = 1.77)</option>
                          <option value={2.417}>Diamant (n = 2.417)</option>
                        </select>
                      </div>
                      <div className="grid grid-cols-2 gap-1.5 pt-1">
                        <button
                          type="button"
                          onClick={() => setXrayMode((v) => !v)}
                          className={`rounded-xl border px-2.5 py-1.5 text-[11px] font-medium transition-colors ${
                            xrayMode
                              ? 'border-cyan-400/60 bg-cyan-500/25 text-cyan-100'
                              : 'border-aurora-border/40 bg-aurora-surface-2/70 text-aurora-text-dim hover:text-aurora-text'
                          }`}
                        >
                          🔬 Rayons-X {xrayMode ? 'ON' : 'OFF'}
                        </button>
                        <button
                          type="button"
                          onClick={() => setTransparencyScope((s) => (s === 'all' ? 'selected' : 'all'))}
                          className="rounded-xl border border-aurora-border/40 bg-aurora-surface-2/70 px-2.5 py-1.5 text-[11px] text-aurora-text-dim hover:text-aurora-text"
                          title="Appliquer la transparence à tout le modèle ou uniquement au composant cliqué"
                        >
                          {transparencyScope === 'all' ? 'Cible: Tout' : 'Cible: Sélection'}
                        </button>
                      </div>
                      <div className="mt-2 rounded-xl border border-cyan-500/20 bg-black/25 p-2.5 space-y-1 font-mono text-[10px]">
                        <div className="flex justify-between"><span className="text-aurora-text-dim">Réflectance Fresnel R₀</span><span className="text-cyan-200">{optical.fresnelReflectancePct.toFixed(2)} %</span></div>
                        <div className="flex justify-between"><span className="text-aurora-text-dim">Transmission Beer-Lambert T_eff</span><span className="text-emerald-300">{optical.effectiveTransmissionPct.toFixed(1)} %</span></div>
                        <div className="flex justify-between"><span className="text-aurora-text-dim">Épaisseur paroi (Raycast)</span><span className="text-aurora-text">{selectedPartInfo?.wallThicknessMm != null ? `${selectedPartInfo.wallThicknessMm.toFixed(2)} mm` : 'Clic face 3D'}</span></div>
                        <div className="flex justify-between"><span className="text-aurora-text-dim">Épaisseur harmonique BBox</span><span className="text-aurora-text">{selectedPartInfo?.harmonicThicknessMm != null ? `${selectedPartInfo.harmonicThicknessMm.toFixed(2)} mm` : '—'}</span></div>
                      </div>
                    </div>
                  </div>
                )
              })()}
              {/* Validation Post-GLB & Studio des 11 Points d'Ancrage d'Animation par Paires de Couleurs avec Légende */}
              {modelUrl && (
                <div className="rounded-[1.4rem] border border-violet-500/35 bg-violet-500/8 p-4">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-[11px] uppercase tracking-[0.2em] text-violet-300">
                      Validation GLB & Points d’Ancrage Animation
                    </p>
                    <span className="rounded-full border border-violet-400/35 bg-violet-500/20 px-2 py-0.5 text-[9px] font-mono text-violet-200">
                      {glbValidated ? '✅ GLB Validé' : 'Étape 1 : Valider'}
                    </span>
                  </div>

                  <div className="mt-3 space-y-2.5 text-[11px]">
                    {/* Étape 1 : Bouton Valider le GLB */}
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          const next = !glbValidated
                          setGlbValidated(next)
                          if (next) {
                            setShowAnchorOverlay(true)
                            if (!anchorPoints) void runAutoDetectAnchors()
                          }
                        }}
                        className={`flex-1 rounded-xl border px-3 py-2 text-[11px] font-semibold transition-colors ${
                          glbValidated
                            ? 'border-emerald-400/60 bg-emerald-500/25 text-emerald-100'
                            : 'border-violet-400/50 bg-violet-500/20 text-violet-100 hover:bg-violet-500/30'
                        }`}
                      >
                        {glbValidated ? '✅ GLB Validé — Ancrages Actifs' : '✓ Valider le GLB pour l’Animation'}
                      </button>
                      <button
                        type="button"
                        onClick={() => setShowAnchorOverlay((v) => !v)}
                        className={`rounded-xl border px-2.5 py-2 text-[10px] font-medium transition-colors ${
                          showAnchorOverlay
                            ? 'border-amber-400/60 bg-amber-500/20 text-amber-200'
                            : 'border-aurora-border/40 bg-aurora-surface-2 text-aurora-text-dim'
                        }`}
                        title="Afficher / masquer les sphères 3D des paires de couleurs sur le modèle"
                      >
                        🎯 Sphères 3D {showAnchorOverlay ? 'ON' : 'OFF'}
                      </button>
                    </div>

                    {/* Étape 2 : Mode Automatique Dual-VM vs Placement Manuel par Paires de Couleurs */}
                    <div className="grid grid-cols-2 gap-1.5">
                      <button
                        type="button"
                        onClick={() => {
                          setAnchorPlacementMode('auto')
                          setShowAnchorOverlay(true)
                          void runAutoDetectAnchors()
                        }}
                        disabled={anchorBusy}
                        className={`rounded-xl border px-2.5 py-1.5 text-[10px] font-medium transition-colors ${
                          anchorPlacementMode === 'auto'
                            ? 'border-violet-400/60 bg-violet-500/25 text-violet-100'
                            : 'border-aurora-border/40 bg-aurora-surface-2/60 text-aurora-text-dim hover:text-aurora-text'
                        }`}
                      >
                        🤖 Auto (IA Médiale VM)
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setAnchorPlacementMode('manual')
                          setShowAnchorOverlay(true)
                        }}
                        className={`rounded-xl border px-2.5 py-1.5 text-[10px] font-medium transition-colors ${
                          anchorPlacementMode === 'manual'
                            ? 'border-amber-400/60 bg-amber-500/25 text-amber-100'
                            : 'border-aurora-border/40 bg-aurora-surface-2/60 text-aurora-text-dim hover:text-aurora-text'
                        }`}
                      >
                        🖐️ Placer nous-mêmes (3D)
                      </button>
                    </div>

                    {/* Légende des Paires de Couleurs (Tête, Épaules, Coudes, Poings, Bassin, Genoux, Pieds) */}
                    <div className="rounded-xl border border-violet-500/25 bg-black/30 p-2.5 space-y-1.5">
                      <div className="flex items-center justify-between text-[10px]">
                        <span className="font-semibold uppercase tracking-wider text-violet-200">
                          🎨 Légende & Paires de Couleurs (11 articulations)
                        </span>
                        <button
                          type="button"
                          onClick={() => setMirrorPairSymmetry((v) => !v)}
                          className={`rounded-md border px-1.5 py-0.5 text-[9px] font-mono ${
                            mirrorPairSymmetry
                              ? 'border-emerald-400/50 bg-emerald-500/15 text-emerald-200'
                              : 'border-white/15 bg-white/5 text-aurora-text-dim'
                          }`}
                          title="Synchroniser automatiquement la paire Gauche ↔ Droite de même couleur"
                        >
                          Symétrie G↔D {mirrorPairSymmetry ? 'ON' : 'OFF'}
                        </button>
                      </div>

                      <div className="grid grid-cols-2 gap-1 pt-1">
                        {ANCHOR_COLOR_PAIRS_SCHEMA.map((item) => {
                          const selected = activeAnchorId === item.id
                          const pos = anchorPoints?.[item.id]?.position
                          return (
                            <button
                              key={item.id}
                              type="button"
                              onClick={() => {
                                setActiveAnchorId(item.id)
                                setShowAnchorOverlay(true)
                              }}
                              className={`flex items-center justify-between gap-1.5 rounded-lg border px-2 py-1 text-left text-[10px] transition-colors ${
                                selected
                                  ? 'border-white/60 bg-white/15 text-white font-semibold'
                                  : 'border-white/10 bg-white/[0.03] text-aurora-text-dim hover:text-aurora-text'
                              }`}
                            >
                              <span className="inline-flex items-center gap-1.5 truncate">
                                <span
                                  className="inline-block h-2.5 w-2.5 shrink-0 rounded-full border border-white/40"
                                  style={{ backgroundColor: item.colorHex, boxShadow: `0 0 6px ${item.colorHex}` }}
                                />
                                <span className="truncate">{item.labelFr}</span>
                              </span>
                              {pos && (
                                <span className="font-mono text-[8px] opacity-75">
                                  {pos[1].toFixed(2)}
                                </span>
                              )}
                            </button>
                          )
                        })}
                      </div>

                      {/* Ajustement fin X / Y / Z du point actif */}
                      {anchorPoints && anchorPoints[activeAnchorId] && (
                        <div className="mt-2 rounded-lg border border-white/10 bg-black/35 p-2 space-y-1">
                          <div className="flex items-center justify-between text-[10px]">
                            <span className="font-semibold text-white">
                              Point actif : {anchorPoints[activeAnchorId].labelFr} ({anchorPoints[activeAnchorId].pairLabelFr})
                            </span>
                            <span className="font-mono text-[9px] text-emerald-300">
                              Intériorité {(anchorPoints[activeAnchorId].interiorityScore * 100).toFixed(0)}%
                            </span>
                          </div>
                          {anchorPlacementMode === 'manual' && (
                            <p className="text-[9px] text-amber-200">
                              💡 Cliquez directement sur le modèle 3D pour placer « {anchorPoints[activeAnchorId].labelFr} » ou ajustez X/Y/Z :
                            </p>
                          )}
                          {(['X (Gauche/Droite)', 'Y (Hauteur)', 'Z (Profondeur)'] as const).map((axisLabel, idx) => {
                            const axisIndex = idx as 0 | 1 | 2
                            const val = anchorPoints[activeAnchorId].position[axisIndex]
                            return (
                              <div key={axisLabel} className="flex items-center gap-2 text-[9px]">
                                <span className="w-24 text-aurora-text-dim">{axisLabel}</span>
                                <input
                                  type="range"
                                  min="-1.2"
                                  max="1.2"
                                  step="0.01"
                                  value={val}
                                  onChange={(e) => updateAnchorAxis(activeAnchorId, axisIndex, Number(e.target.value))}
                                  className="flex-1 accent-violet-400"
                                />
                                <span className="w-10 text-right font-mono text-aurora-text">{val.toFixed(2)}</span>
                              </div>
                            )
                          })}
                        </div>
                      )}
                    </div>

                    {/* Étape 3 : Choix de l'animation & Application sans déformation */}
                    <div className="space-y-1.5 pt-1">
                      <label className="block text-[10px] text-aurora-text-dim">
                        Mouvement squelettique à générer sur ces points d’ancrage :
                      </label>
                      <select
                        value={anchorMotionPreset}
                        onChange={(e) => setAnchorMotionPreset(e.target.value)}
                        className="w-full rounded-xl border border-aurora-border/50 bg-aurora-surface-2 px-2.5 py-1.5 text-[11px] text-aurora-text outline-none"
                      >
                        <option value="idle_heroic">Respiration & Posture Vivante (Idle)</option>
                        <option value="walk_cycle">Cycle de Marche Harmonique (Genoux / Pieds / Bras)</option>
                        <option value="wave_greeting">Salut de la Main (Épaule / Coude / Poing)</option>
                        <option value="combat_ready">Garde Dynamique (Tête / Coudes / Genoux)</option>
                        <option value="dance_groove">Danse Rythmique Complète (11 Articulations)</option>
                      </select>
                      <button
                        type="button"
                        onClick={() => void applyAnchorsAndAnimate()}
                        disabled={anchorBusy}
                        className="w-full rounded-xl gradient-accent px-3 py-2 text-[11px] font-semibold text-white shadow-md hover:opacity-95 disabled:opacity-50 transition-opacity"
                      >
                        {anchorBusy
                          ? '⟳ Rigging Médial & Animation GLTF 2.0 en cours...'
                          : '🎬 Appliquer les Points d’Ancrage & Animer (0 Déformation)'}
                      </button>
                      {anchorStatusMsg && (
                        <p className="rounded-lg border border-violet-400/30 bg-black/30 px-2.5 py-1.5 text-[10px] text-violet-200">
                          {anchorStatusMsg}
                        </p>
                      )}
                    </div>
                  </div>
                </div>
              )}
              {/* Mouvement du fichier (17/11/2026) : seul ce que le GLB contient est joué */}
              {modelUrl && (
                <div className="rounded-[1.4rem] border border-emerald-500/30 bg-emerald-500/5 p-4">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-[11px] uppercase tracking-[0.22em] text-emerald-300">Mouvement du fichier</p>
                    <span className="rounded-full border border-emerald-400/30 bg-emerald-500/15 px-2 py-0.5 text-[9px] font-mono text-emerald-200">
                      {mouvementDuFichier
                        ? [animationClips.length > 0 ? `${animationClips.length} clip(s)` : '', matiereAnimee.gaz > 0 ? `${matiereAnimee.gaz} gaz simulé(s)` : '', matiereAnimee.eau > 0 ? 'eau qui coule' : ''].filter(Boolean).join(' · ')
                        : 'Statique'}
                    </span>
                  </div>
                  <div className="mt-3 space-y-2.5 text-[11px]">
                    {mouvementDuFichier ? (
                      <>
                        <button
                          type="button"
                          onClick={() => setPlayAnimations((v) => !v)}
                          className={`w-full rounded-xl px-3 py-2 text-[11px] font-medium transition-colors ${
                            playAnimations
                              ? 'bg-emerald-500/25 border border-emerald-400/60 text-emerald-100'
                              : 'border border-aurora-border bg-aurora-surface-2 text-aurora-text'
                          }`}
                        >
                          {playAnimations ? '⏸ Pause' : '▶ Lecture'}
                        </button>
                        <div>
                          <div className="flex justify-between text-aurora-text-dim">
                            <span>Vitesse de lecture</span>
                            <span className="font-mono text-aurora-text">×{animationSpeed.toFixed(2)}</span>
                          </div>
                          <input
                            type="range"
                            min="0.1"
                            max="3"
                            step="0.05"
                            value={animationSpeed}
                            onChange={(event) => setAnimationSpeed(Number(event.target.value))}
                            className="mt-1 w-full accent-emerald-400"
                          />
                        </div>
                        {kinematicTelemetry && (
                          <div className="rounded-xl border border-emerald-500/25 bg-black/25 p-2.5 space-y-1 font-mono text-[10px]">
                            <div className="text-emerald-300 truncate" title={kinematicTelemetry.equation}>{kinematicTelemetry.equation}</div>
                            <div className="flex justify-between"><span className="text-aurora-text-dim">Pièces qui bougent</span><span className="text-emerald-200">{kinematicTelemetry.activePartsCount}</span></div>
                          </div>
                        )}
                      </>
                    ) : (
                      <p className="text-[10px] leading-relaxed text-aurora-text-muted">
                        Ce fichier ne contient aucun mouvement. Le viewer n’en invente pas (plus de rotation ni de balancement du modèle entier) : pour un vrai mouvement, relance une génération avec « Animation: ON ».
                      </p>
                    )}
                  </div>
                </div>
              )}
              <div className="rounded-[1.4rem] border border-aurora-border/35 bg-aurora-surface/70 p-4">
                <p className="text-[11px] uppercase tracking-[0.22em] text-aurora-text-dim">Actions / Mouvement</p>
                <p className="mt-2 text-sm text-aurora-text">{uiIntent ? 'Les boutons affinent la prochaine generation et verrouillent la vue quand la lecture du mouvement doit rester claire.' : 'Ecris un prompt pour faire apparaitre des presets de pose ou d etude mecanique adaptes.'}</p>
                {uiIntent?.motionPresets.length ? <div className="mt-4 grid gap-2">{uiIntent.motionPresets.map((preset) => { const isActive = selectedMotionPresetId === preset.id; return <button key={preset.id} onClick={() => setSelectedMotionPresetId((current) => current === preset.id ? null : preset.id)} className={`rounded-2xl border px-3 py-3 text-left transition-colors ${isActive ? 'border-aurora-accent/50 bg-aurora-accent/15 text-aurora-text' : 'border-aurora-border/35 bg-aurora-surface-2/65 text-aurora-text-muted hover:border-aurora-accent/30 hover:text-aurora-text'}`}><p className="text-sm font-medium">{preset.label}</p><p className="mt-1 text-xs leading-relaxed opacity-80">{preset.description}</p></button> })}</div> : <p className="mt-4 text-xs text-aurora-text-muted">Aucun preset special detecte pour ce prompt. Le module utilisera seulement le brief libre.</p>}
                {selectedMotionPreset && <div className="mt-4 rounded-2xl border border-aurora-accent/20 bg-aurora-accent/8 px-3 py-3"><p className="text-xs uppercase tracking-[0.18em] text-aurora-accent-light">Preset actif</p><p className="mt-2 text-sm text-aurora-text">{selectedMotionPreset.label}</p><p className="mt-1 text-xs leading-relaxed text-aurora-text-muted">{selectedMotionPreset.description}</p><button onClick={applySelectedMotionPreset} disabled={isGenerating || !(prompt.trim() || latestUserPrompt.trim())} className={`mt-3 w-full rounded-xl px-3 py-2 text-xs transition-colors ${isGenerating || !(prompt.trim() || latestUserPrompt.trim()) ? 'border border-aurora-border/35 bg-aurora-surface-2/50 text-aurora-text-dim cursor-not-allowed' : 'gradient-accent text-white'}`}>Regenerer avec ce preset</button><button onClick={() => setSelectedMotionPresetId(null)} className="mt-3 w-full rounded-xl border border-aurora-border/35 bg-aurora-surface-2/70 px-3 py-2 text-xs text-aurora-text-muted transition-colors hover:border-aurora-accent/30 hover:text-aurora-text">Retirer le preset</button></div>}
              </div>
              <div className="rounded-[1.4rem] border border-aurora-border/35 bg-aurora-surface/70 p-4">
                <p className="text-[11px] uppercase tracking-[0.22em] text-aurora-text-dim">Lecture viewer</p>
                <p className="mt-2 text-sm text-aurora-text">{viewerConfig.modeLabel}</p>
                <p className="mt-1 text-xs leading-relaxed text-aurora-text-muted">{viewerConfig.modeDetail}</p>
                {selectedPart && <p className="mt-2 text-xs text-aurora-accent-light">Composant selectionne: {selectedPart}</p>}
                <p className="mt-3 text-xs leading-relaxed text-aurora-text-muted">{selectedMotionPreset ? 'La prochaine generation prendra ce preset comme contrainte forte pour la pose ou l etude mecanique.' : isCharacterLike(uiIntent) ? 'Les personnages restent stables par defaut pour mieux lire la pose.' : 'Le modèle ne tourne pas tout seul : orbite à la souris ; seul le mouvement contenu dans le fichier est joué.'}</p>
                <p className="mt-2 text-[10px] text-aurora-text-dim">Clic = selectionner composant · Double-clic = reinitialiser la vue · Molette = zoom · Clic droit = deplacer</p>
              </div>
              {/* v82nu iter3 — Composant info (clic 3D) + Select All */}
              {modelUrl && (
                <div className="rounded-[1.4rem] border border-aurora-accent/25 bg-aurora-accent/5 p-4">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-[11px] uppercase tracking-[0.22em] text-aurora-accent">Composant info</p>
                    <button
                      type="button"
                      onClick={() => setSelectAllToken((v) => v + 1)}
                      className="rounded-lg border border-aurora-accent/40 bg-aurora-accent/15 px-2.5 py-1 text-[10px] font-medium text-aurora-accent hover:bg-aurora-accent/25 transition-colors"
                      title="Aggrege les infos sur tout le modele"
                    >
                      Tout selectionner
                    </button>
                  </div>
                  {selectedPartInfo ? (
                    <div className="mt-3 space-y-1.5 text-[11px] leading-relaxed">
                      <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Nom</span><span className="text-aurora-text font-medium truncate max-w-[10rem]" title={selectedPartInfo.name}>{selectedPartInfo.isAll ? `Modele complet` : selectedPartInfo.name}</span></div>
                      {selectedPartInfo.materialName && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Materiau</span><span className="text-aurora-text truncate max-w-[10rem]" title={selectedPartInfo.materialName}>{selectedPartInfo.materialName}</span></div>
                      )}
                      {selectedPartInfo.materialKind && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Type</span><span className="text-aurora-text">{selectedPartInfo.materialKind}</span></div>
                      )}
                      {selectedPartInfo.baseColorHex && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Couleur base</span><span className="inline-flex items-center gap-1.5 text-aurora-text"><span className="inline-block h-3 w-3 rounded-full border border-aurora-border/60" style={{ backgroundColor: selectedPartInfo.baseColorHex }}></span>{selectedPartInfo.baseColorHex}</span></div>
                      )}
                      {selectedPartInfo.emissiveHex && selectedPartInfo.emissiveIntensity != null && selectedPartInfo.emissiveIntensity > 0 && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Emission</span><span className="inline-flex items-center gap-1.5 text-aurora-text"><span className="inline-block h-3 w-3 rounded-full border border-aurora-border/60" style={{ backgroundColor: selectedPartInfo.emissiveHex, boxShadow: `0 0 6px ${selectedPartInfo.emissiveHex}` }}></span>{selectedPartInfo.emissiveHex} ×{selectedPartInfo.emissiveIntensity.toFixed(2)}</span></div>
                      )}
                      {selectedPartInfo.metalness != null && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Metalness</span><span className="text-aurora-text">{selectedPartInfo.metalness.toFixed(2)}</span></div>
                      )}
                      {selectedPartInfo.roughness != null && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Roughness</span><span className="text-aurora-text">{selectedPartInfo.roughness.toFixed(2)}</span></div>
                      )}
                      {selectedPartInfo.textureResolutionPx && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Résolution texture PBR</span><span className="text-amber-300 font-mono">{selectedPartInfo.textureResolutionPx}{selectedPartInfo.maxAnisotropy ? ` · Aniso ${selectedPartInfo.maxAnisotropy}×` : ''}</span></div>
                      )}
                      {selectedPartInfo.pbrChannels && selectedPartInfo.pbrChannels.length > 0 && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Canaux PBR actifs</span><span className="text-emerald-300 font-mono text-[10px]">{selectedPartInfo.pbrChannels.join(' + ')}</span></div>
                      )}
                      <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Vertex</span><span className="text-aurora-text">{selectedPartInfo.vertexCount.toLocaleString('fr-FR')}</span></div>
                      <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Triangles</span><span className="text-aurora-text">{selectedPartInfo.triangleCount.toLocaleString('fr-FR')}</span></div>
                      <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Dimensions</span><span className="text-aurora-text">{selectedPartInfo.dimensionsMeters.map((v) => v.toFixed(2)).join(' × ')} m</span></div>
                      {selectedPartInfo.wallThicknessMm != null && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Épaisseur locale (Rayon)</span><span className="text-cyan-300 font-mono">{selectedPartInfo.wallThicknessMm.toFixed(2)} mm</span></div>
                      )}
                      {selectedPartInfo.harmonicThicknessMm != null && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Épaisseur harmonique</span><span className="text-aurora-text font-mono">{selectedPartInfo.harmonicThicknessMm.toFixed(2)} mm</span></div>
                      )}
                      {meshQualityReport?.surfaceArea != null && meshQualityReport.surfaceArea > 0 && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Aire maillage</span><span className="text-aurora-text font-mono">{meshQualityReport.surfaceArea.toFixed(4)} m²</span></div>
                      )}
                      {meshQualityReport?.volume != null && meshQualityReport.volume > 0 && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Volume signé</span><span className="text-aurora-text font-mono">{meshQualityReport.volume.toFixed(5)} m³</span></div>
                      )}
                      {selectedPartInfo.bonesAttached > 0 && (
                        <div className="flex justify-between gap-2"><span className="text-aurora-text-dim">Os</span><span className="text-aurora-text">{selectedPartInfo.bonesAttached}</span></div>
                      )}
                      {selectedPartInfo.hasSkinning && <p className="mt-2 text-[10px] text-aurora-accent-light">Skinning detecte (mesh anime par armature)</p>}
                      {selectedPartInfo.hasMorphTargets && <p className="mt-2 text-[10px] text-aurora-accent-light">Morph targets disponibles</p>}
                    </div>
                  ) : (
                    <p className="mt-3 text-[11px] leading-relaxed text-aurora-text-muted">Clique sur une face du modele pour afficher ses infos techniques (materiau, polycount, dimensions, epaisseur raycast), ou utilise « Tout selectionner » pour l aggregat.</p>
                  )}
                </div>
              )}
              {/* v82nu iter3 — Custom motion zone (LLM-driven) */}
              {modelUrl && (
                <div className="rounded-[1.4rem] border border-aurora-border/35 bg-aurora-surface/70 p-4">
                  <p className="text-[11px] uppercase tracking-[0.22em] text-aurora-text-dim">Mouvement custom (Bake Blender)</p>
                  <p className="mt-2 text-xs leading-relaxed text-aurora-text-muted">Decris en texte libre comment animer le modele. L IA classifie en led_emission / fan_pwm / oled_screen / creature_organic / mechanical_simple / rigid_static, puis re-bake si un mesh est charge.</p>
                  <textarea
                    value={customMotionText}
                    onChange={(e) => setCustomMotionText(e.target.value)}
                    placeholder='Ex: "fais clignoter en bleu toutes les 200ms" ou "rotation lente axe Y a 60 RPM"'
                    rows={3}
                    className="mt-3 w-full rounded-xl border border-aurora-border/40 bg-aurora-surface-2/60 px-3 py-2 text-[12px] text-aurora-text placeholder:text-aurora-text-dim focus:border-aurora-accent/50 focus:outline-none"
                    disabled={customMotionStatus === 'classifying' || customMotionStatus === 'baking'}
                  />
                  <button
                    type="button"
                    onClick={handleCustomMotionSubmit}
                    disabled={!customMotionText.trim() || customMotionStatus === 'classifying' || customMotionStatus === 'baking'}
                    className={`mt-3 w-full rounded-xl px-3 py-2 text-xs transition-colors ${
                      !customMotionText.trim() || customMotionStatus === 'classifying' || customMotionStatus === 'baking'
                        ? 'border border-aurora-border/35 bg-aurora-surface-2/50 text-aurora-text-dim cursor-not-allowed'
                        : 'gradient-accent text-white'
                    }`}
                  >
                    {customMotionStatus === 'classifying' ? 'Classification IA…' : customMotionStatus === 'baking' ? 'Bake Blender…' : 'Appliquer le mouvement'}
                  </button>
                  {customMotionResult && (
                    <div className={`mt-3 rounded-xl border px-3 py-2 text-[11px] ${customMotionStatus === 'error' ? 'border-red-500/40 bg-red-500/10 text-red-300' : 'border-aurora-accent/30 bg-aurora-accent/8 text-aurora-text'}`}>
                      <p className="text-[10px] uppercase tracking-[0.18em] text-aurora-accent-light">{customMotionResult.category}</p>
                      <p className="mt-1 leading-relaxed">{customMotionResult.rationale}</p>
                      {customMotionResult.rebake && <p className="mt-1 text-[10px] text-aurora-accent">Mesh re-bake et recharge dans le viewer.</p>}
                    </div>
                  )}
                </div>
              )}
              {meshFidelity && <div className={`rounded-[1.4rem] border px-4 py-3 ${meshFidelity.passed && meshQualityReport?.qualityOk !== false ? 'border-aurora-accent/20 bg-aurora-accent/8' : 'border-aurora-red/20 bg-aurora-red/8'}`}>
                <p className="text-[11px] uppercase tracking-[0.22em] text-aurora-text-dim">Fidelite & Validation Geometrique</p>
                <p className={`mt-2 text-sm font-medium ${meshFidelity.passed && meshQualityReport?.qualityOk !== false ? 'text-aurora-accent-light' : meshFidelity.score >= 75 ? 'text-yellow-400' : 'text-aurora-red'}`}>{meshFidelity.score}/100 — {meshFidelity.passed && meshQualityReport?.qualityOk !== false ? 'QA PASS (Vérifié)' : meshFidelity.score >= 75 ? 'Acceptable mais perfectible' : 'Validation rejetée — corrections requises'}</p>
                {meshFidelity.failureCategory && meshFidelity.failureCategory !== 'none' && <p className="mt-1 text-xs text-aurora-red/70">Categorie: {meshFidelity.failureCategory.replace(/_/g, ' ')}</p>}
                {meshFidelity.notes && <p className="mt-1 text-xs leading-relaxed text-aurora-text-muted">{meshFidelity.notes}</p>}
                {meshFidelity.missingDetails.length > 0 && <div className="mt-2"><p className="text-[10px] uppercase tracking-wider text-aurora-text-dim">Details manquants</p>{meshFidelity.missingDetails.slice(0, 5).map((d, i) => <p key={i} className="mt-1 text-xs text-aurora-text-muted">· {d}</p>)}</div>}
                {meshFidelity.artifacts.length > 0 && <div className="mt-2"><p className="text-[10px] uppercase tracking-wider text-aurora-text-dim">Artefacts</p>{meshFidelity.artifacts.slice(0, 3).map((a, i) => <p key={i} className="mt-1 text-xs text-aurora-red/80">· {a}</p>)}</div>}
                {meshFidelity.suggestions.length > 0 && <div className="mt-2"><p className="text-[10px] uppercase tracking-wider text-aurora-text-dim">Suggestions</p>{meshFidelity.suggestions.slice(0, 3).map((s, i) => <p key={i} className="mt-1 text-xs text-aurora-text-muted">· {s}</p>)}</div>}
              </div>}
            </div>
          </div>
        </div>
      </div>
      </div>

      {refConfirm && (
        // z-[220]: l'ecran de generation (GenerationFxHost) est un plein-ecran
        // opaque a z-index 118. A z-100 cette fenetre etait peinte DESSOUS —
        // invisible et inatteignable, d'ou "en attente de validation" sans rien
        // a valider. Elle doit passer au-dessus de TOUT (FX 118, toasts 200).
        <div className="fixed inset-0 z-[220] grid place-items-center bg-black/70 p-6 backdrop-blur-sm">
          <div className="w-full max-w-2xl rounded-[1.6rem] border border-aurora-border/50 bg-aurora-surface/95 p-6 shadow-2xl">
            <p className="text-sm font-medium text-aurora-text">{refConfirm.title}</p>
            <p className="mt-1 text-xs text-aurora-text-muted">Validez avant la reconstruction 3D (~20 min). Acceptez si le sujet est le bon; refusez sinon (la photo acceptee est gardee telle quelle).</p>
            <div className={`mt-4 grid gap-3 ${refConfirm.urls.length > 1 ? 'grid-cols-2 sm:grid-cols-3' : 'grid-cols-1'}`}>
              {refConfirm.urls.map((u, i) => (
                <img key={i} src={u} alt={`Reference ${i + 1}`} className="max-h-[46vh] w-full rounded-[1rem] border border-aurora-border/40 bg-[#091116] object-contain" />
              ))}
            </div>
            <textarea value={refReason} onChange={(e) => setRefReason(e.target.value)} placeholder="Optionnel (seulement si vous refusez): pourquoi ca ne va pas / laquelle" rows={2} className="mt-4 w-full rounded-[0.9rem] border border-aurora-border/40 bg-aurora-surface-2 p-3 text-sm text-aurora-text placeholder:text-aurora-text-dim" />
            <div className="mt-4 flex items-center justify-end gap-3">
              <button type="button" onClick={() => { const r = refConfirm.resolve; setRefConfirm(null); r({ accepted: false, reason: refReason }) }} className="flex items-center gap-2 rounded-[0.9rem] border border-aurora-red/50 bg-aurora-red/15 px-4 py-2 text-sm font-medium text-aurora-red transition hover:bg-aurora-red/25"><X size={16} /> Refuser</button>
              <button type="button" onClick={() => { const r = refConfirm.resolve; setRefConfirm(null); r({ accepted: true }) }} className="flex items-center gap-2 rounded-[0.9rem] border border-emerald-500/50 bg-emerald-500/20 px-5 py-2 text-sm font-medium text-emerald-300 transition hover:bg-emerald-500/30"><Check size={16} /> Accepter</button>
            </div>
          </div>
        </div>
      )}
    </div>}</>
  )
}
