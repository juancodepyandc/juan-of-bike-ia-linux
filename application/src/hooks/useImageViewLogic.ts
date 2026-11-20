import { deciderIntentImage } from '../services/imageRequestUnderstanding.ts'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { emitGenerationFx, fxAsk, useGenerationFxEmitter, useGenerationFxResult } from '../components/generationFx/fxBus.ts'
import { registerComfyRun } from '../components/generationFx/comfyProgress.ts'
import { waitForComfyImages, type ComfyImageOutput } from '../services/comfyJobMonitor.ts'
import {
  computeAspectPreservingFluxDims,
  createFluxWorkflow,
  detectPromptExplicitAspectDims,
  getAvailableStyles,
  type FluxStyle,
} from '../utils/fluxWorkflow.ts'
import { parseImageIntent, buildNegativePrompt, resolveReferenceDenoise, type ParsedImageIntent } from '../utils/imagePromptParser.ts'
import {
  assembleKontextInstruction,
  buildStagedKontextEditPlan,
  createFluxKontextWorkflow,
  resolveKontextModel,
  shouldUseStagedKontextEditPlan,
  type StitchDirection,
} from '../utils/fluxKontextWorkflow.ts'
import { translateEditInstructionToEnglish } from '../utils/kontextInstructionTranslator.ts'
import {
  detectSubjectToResearch,
  resolveSubjectReference,
  buildAppearanceClause,
} from '../services/selfInformedReference.ts'
import { findMultipleReferenceVisuals, type ReferenceSearchProfile } from '../services/referenceVisualResearch.ts'
import { analyzeImage } from '../services/visionService.ts'
import {
  IMAGE_MODEL_PACK_LABEL,
  IMAGE_PRIMARY_ENGINE,
  IMAGE_UNET_MODEL,
  VISION_HIGH_QUALITY_MODEL,
  VISION_LIVE_MODEL,
} from '../config/models.ts'
import {
  comfyuiGetHistory,
  comfyuiGetImage,
  comfyuiInterrupt,
  comfyuiQueuePrompt,
  comfyuiRequest,
  comfyuiUploadImage,
  ensureComfyUIRunning,
  freeGpuBeforeFlux,
  ollamaGenerate,
} from '../hooks/useTauri.ts'
import { useAppStore } from '../stores/appStore.ts'
import { useModuleHistoryStore } from '../stores/moduleHistoryStore.ts'
import { computeStreak } from '../utils/streak.ts'
import { useModuleDraftsStore } from '../stores/moduleDraftsStore.ts'
import { saveBlob, loadBlobUrl, pruneOldBlobs } from '../utils/blobStore.ts'
import { RANDOM_IMAGE_PROMPTS, pickRandom as pickRandomCreative } from '../utils/randomCreativePrompts.ts'
import { readHistory, pushHistory, removeHistoryEntry, type PromptHistoryEntry } from '../utils/promptHistory.ts'
import { buildFaithfulCreationPrompt, buildPositiveConstraintBlock, expandHumanImagePromptWithAI, parseBrief } from '../services/imagePromptBuilder.ts'
import {
  buildImageAutocorrectionContract,
  buildImageConversationContext,
  resolveImageConversationStyle,
} from '../services/imageConversationContract.ts'
import {
  claimImageGenerationLock,
  releaseImageGenerationLock,
  renewImageGenerationLock,
} from '../services/imageGenerationSafety.ts'
import type { ConversationSession } from '../stores/moduleHistoryStore.ts'
import { getBridgeUrl, isCloudRuntime, isTauriRuntime } from '../utils/runtime.ts'
import { acquireProject } from '../utils/projectAdmission.ts'


export type GeneratedCard = {
  id: string
  url: string
  prompt: string
  style: FluxStyle
  timestamp: number
  rotation: number
  seed?: number | null
  requestedStyle?: FluxStyle
  styleOverrideReason?: string | null
  sessionId?: string
}

export type QueueImagePromptOptions = {
  promptOverride?: string
  styleOverride?: FluxStyle
}

export type Character = 'natsu' | 'lucy'
export const PORTRAITS: Record<Character, string> = {
  natsu: '/fairy/natsu.png',
  lucy:  '/fairy/lucy.png',
}

export const DIMENSIONS = {
  auto_ref: { w: 1024, h: 1024, upscaleMaxEdge: null as number | null, label: 'Ratio Photo' },
  square: { w: 1024, h: 1024, upscaleMaxEdge: null as number | null, label: '1:1 (1024)' },
  portrait: { w: 832, h: 1216, upscaleMaxEdge: null as number | null, label: '2:3 Portrait' },
  landscape: { w: 1216, h: 832, upscaleMaxEdge: null as number | null, label: '3:2 Paysage' },
  cinema: { w: 1344, h: 768, upscaleMaxEdge: null as number | null, label: '16:9 Cinéma' },
  panorama: { w: 1536, h: 640, upscaleMaxEdge: null as number | null, label: '21:9 Panorama' },
  uhd_4k: { w: 1024, h: 1024, upscaleMaxEdge: 4096 as number | null, label: '4K Ultra-HD' },
  master_8k: { w: 1024, h: 1024, upscaleMaxEdge: 8192 as number | null, label: '8K Master' },
  landscape_8k: { w: 1216, h: 832, upscaleMaxEdge: 8192 as number | null, label: '8K Paysage' },
} as const
export type DimensionId = keyof typeof DIMENSIONS

async function readImageBlobDimensions(blob: Blob): Promise<{ width: number; height: number } | null> {
  if (typeof window === 'undefined') return null
  if (typeof createImageBitmap === 'function') {
    try {
      const bmp = await createImageBitmap(blob)
      const dims = bmp.width > 0 && bmp.height > 0 ? { width: bmp.width, height: bmp.height } : null
      bmp.close?.()
      if (dims) return dims
    } catch {
      // fallback HTMLImageElement
    }
  }
  return await new Promise((resolve) => {
    const url = URL.createObjectURL(blob)
    const img = new Image()
    img.onload = () => {
      const w = img.naturalWidth
      const h = img.naturalHeight
      URL.revokeObjectURL(url)
      resolve(w > 0 && h > 0 ? { width: w, height: h } : null)
    }
    img.onerror = () => {
      URL.revokeObjectURL(url)
      resolve(null)
    }
    img.src = url
  })
}

async function blobToDataUrl(blob: Blob): Promise<string> {
  return await new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onloadend = () => resolve(String(reader.result || ''))
    reader.onerror = reject
    reader.readAsDataURL(blob)
  })
}

async function requestCutoutBlob(
  blob: Blob,
  promptLabel: string,
  comfyFilename?: string,
): Promise<{ blob: Blob; savedRel?: string } | null> {
  if (typeof window === 'undefined') return null
  const bridge = getBridgeUrl()
  const dataUrl = await blobToDataUrl(blob)
  const resp = await fetch(`${bridge}/api/image/cutout`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      data_url: dataUrl,
      filename: comfyFilename,
      prompt: promptLabel,
    }),
  })
  if (!resp.ok) return null
  const payload = await resp.json().catch(() => null)
  if (!payload?.ok || typeof payload?.data_url !== 'string') return null
  const outBlob = await fetch(payload.data_url).then((r) => r.blob())
  return {
    blob: outBlob,
    savedRel: typeof payload.path === 'string' ? payload.path : undefined,
  }
}

function readCharacter(): Character {
  try {
    const v = window.localStorage.getItem('ft-who')
    return v === 'lucy' ? 'lucy' : 'natsu'
  } catch { return 'natsu' }
}

function pickRotation() { return Math.random() * 6 - 3 }

// v86 : reprise conversationnelle. Chaque message assistant encode l'id du
// blob ([id:...]) pour reconstruire la galerie d'une session passee de facon
// robuste (loadBlobUrl survit au reload, l'URL blob non). Fallback sur l'URL
// inline si l'id manque (vieux messages) ou si le blob a ete elague.
const SESSION_IMG_ID_RE = /\[id:([^\]]+)\]/
const SESSION_IMG_URL_RE = /\[image:([^\]]+)\]/i
const SESSION_STYLE_RE = /\bstyle(?:_override)?:([a-z_]+)/i

async function buildSessionCards(session: ConversationSession): Promise<GeneratedCard[]> {
  const cards: GeneratedCard[] = []
  const messages = session.messages
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const m = messages[i]
    if (m.role !== 'assistant') continue
    const cardId = m.content.match(SESSION_IMG_ID_RE)?.[1]?.trim()
    const style = (m.content.match(SESSION_STYLE_RE)?.[1] as FluxStyle) || 'none'
    let promptSource = ''
    for (let j = i - 1; j >= 0; j -= 1) {
      if (messages[j].role === 'user') { promptSource = messages[j].content; break }
    }
    let url: string | null = null
    if (cardId) url = await loadBlobUrl(cardId)
    if (!url) {
      const candidate = m.content.match(SESSION_IMG_URL_RE)?.[1] || m.images?.[0] || null
      if (candidate) url = candidate
    }
    if (!url) continue
    cards.push({
      id: cardId || `sess-${session.id}-${m.timestamp}`,
      url,
      prompt: promptSource,
      style,
      timestamp: m.timestamp,
      rotation: pickRotation(),
    })
  }
  return cards
}

async function waitForComfyOutput(promptId: string, signal: AbortSignal): Promise<ComfyImageOutput[]> {
  return waitForComfyImages(promptId, signal, comfyuiGetHistory)
}

async function imageBlobLooksBlack(blob: Blob): Promise<boolean> {
  if (!blob || typeof createImageBitmap !== 'function') return false
  let bitmap: ImageBitmap | null = null
  try {
    bitmap = await createImageBitmap(blob)
    const canvas = document.createElement('canvas')
    canvas.width = 32
    canvas.height = 32
    const ctx = canvas.getContext('2d', { willReadFrequently: true })
    if (!ctx) return false
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data
    let sumLuma = 0
    let maxRgb = 0
    let count = 0
    for (let i = 0; i < data.length; i += 4) {
      const a = data[i + 3]
      if (a < 4) continue
      const r = data[i]
      const g = data[i + 1]
      const b = data[i + 2]
      sumLuma += 0.2126 * r + 0.7152 * g + 0.0722 * b
      maxRgb = Math.max(maxRgb, r, g, b)
      count += 1
    }
    return count > 0 && sumLuma / count < 2 && maxRgb < 8
  } catch {
    return false
  } finally {
    bitmap?.close()
  }
}

export function useImageViewLogic() {
  const [who, setWho] = useState<Character>(readCharacter)
  useEffect(() => {
    const t = window.setInterval(() => setWho(readCharacter()), 800)
    return () => window.clearInterval(t)
  }, [])

  // v83 : TOUTES les categories exposees — le slice(0, 10) historique cachait
  // sketch, comic, minimalist, cyberpunk, fantasy et retro dans l'UI.
  const styles = useMemo(() => getAvailableStyles(), [])
  // v83+ : modele LLM pour traduire l'instruction d'edition FR->EN avant Kontext.
  const mainModel = useAppStore((s) => s.mainModel)
  const imgDraft = useModuleDraftsStore((s) => s.drafts.image)
  const setImgDraft = useModuleDraftsStore((s) => s.setDraft)

  const [prompt, setPrompt] = useState<string>(() => imgDraft?.prompt ?? '')
  const [negPrompt, setNegPrompt] = useState<string>(() => (imgDraft?.options?.negPrompt as string) ?? '')
  const [showNeg, setShowNeg] = useState<boolean>(() => Boolean((imgDraft?.options?.negPrompt as string) ?? ''))
  const [style, setStyle] = useState<FluxStyle>(() => ((imgDraft?.style as FluxStyle) ?? 'none'))

  useEffect(() => {
    const id = window.setTimeout(() => {
      setImgDraft('image', { prompt, style, options: { negPrompt } })
    }, 200)
    return () => window.clearTimeout(id)
  }, [prompt, style, negPrompt, setImgDraft])

  const [refPreview, setRefPreview] = useState<string | null>(null)
  const [refFilename, setRefFilename] = useState<string | null>(null)
  const [refDenoise, setRefDenoise] = useState(0.7)
  const [refUploading, setRefUploading] = useState(false)
  const [refNaturalSize, setRefNaturalSize] = useState<{ width: number; height: number } | null>(null)
  const manualDimOverrideRef = useRef(false)
  // v87 : seconde reference = SOURCE d'extraction. Quand elle est presente,
  // l'edition devient une INJECTION multi-image (element de la 2e image inseré
  // dans la 1re via ImageStitch + Kontext). Necessite le moteur Kontext.
  const [refPreview2, setRefPreview2] = useState<string | null>(null)
  const [refFilename2, setRefFilename2] = useState<string | null>(null)
  const [refUploading2, setRefUploading2] = useState(false)
  const [seed, setSeed] = useState<string>(() => (imgDraft?.options?.seed as string) ?? '')
  const [batch, setBatch] = useState<1 | 2 | 3 | 4>(() => ((imgDraft?.options?.batch as 1|2|3|4) ?? 1))
  const [dimensions, setDimensionsState] = useState<DimensionId>(() => {
    const saved = imgDraft?.options?.dimensions as DimensionId | undefined
    return saved && saved !== 'auto_ref' && saved in DIMENSIONS ? saved : 'square'
  })
  const setDimensions = useCallback((next: DimensionId) => {
    manualDimOverrideRef.current = next !== 'auto_ref'
    setDimensionsState(next)
  }, [])
  useEffect(() => {
    setImgDraft('image', { options: { seed, batch, dimensions } })
  }, [seed, batch, dimensions, setImgDraft])
  const resolvedDimensions = useMemo(() => {
    const preset = DIMENSIONS[dimensions] || DIMENSIONS.square
    if ((dimensions === 'auto_ref' || (!manualDimOverrideRef.current && refFilename)) && refNaturalSize) {
      const aligned = computeAspectPreservingFluxDims(refNaturalSize.width, refNaturalSize.height, 1.048576)
      return { width: aligned.width, height: aligned.height, upscaleMaxEdge: preset.upscaleMaxEdge }
    }
    return { width: preset.w, height: preset.h, upscaleMaxEdge: preset.upscaleMaxEdge }
  }, [dimensions, refFilename, refNaturalSize])

  const [images, setImages] = useState<GeneratedCard[]>([])
  const [current, setCurrent] = useState<GeneratedCard | null>(null)
  const imageHistorySessions = useModuleHistoryStore((s) => s.sessions)
  const activeImageSessionId = useModuleHistoryStore((s) => s.activeSessionId.image)
  const activeImageSession = useMemo(
    () => useModuleHistoryStore.getState().getActiveSession('image'),
    [activeImageSessionId, imageHistorySessions],
  )
  const recentImageMessages = useMemo(
    () => activeImageSession.messages.slice(-8),
    [activeImageSession],
  )
  const imageStreak = useMemo(() => {
    const ts: number[] = []
    const legacyHist = useModuleHistoryStore.getState().histories['image'] || []
    for (const m of legacyHist) {
      if (m.role === 'assistant' && m.timestamp) ts.push(m.timestamp)
    }
    for (const s of imageHistorySessions) {
      if (s.module !== 'image') continue
      for (const m of s.messages) {
        if (m.role === 'assistant' && m.timestamp) ts.push(m.timestamp)
      }
    }
    return computeStreak(ts)
  }, [imageHistorySessions])
  const [history, setHistory] = useState<PromptHistoryEntry[]>(() => readHistory('image'))
  // v86 : la galerie reflete TOUJOURS la session cible. Session avec images
  // recuperables → elles reapparaissent ; nouvelle session vide → le canvas
  // se vide (vraie bascule de conversation, pas un cumul d'images orphelines).
  const restoreSessionGallery = useCallback(async (session: ConversationSession) => {
    const cards = await buildSessionCards(session)
    setImages(cards.slice(0, 24))
    setCurrent(cards[0] ?? null)
  }, [])
  const onImageSessionChange = useCallback((session: ConversationSession) => {
    // v86 : ouvrir une session de l'historique = VRAIE reprise conversationnelle,
    // plus un simple copier-coller du prompt. On restaure la galerie de cette
    // session (les images reapparaissent, le fil "Continuite active" se met a
    // jour) et on laisse le prompt vide pour CONTINUER l'edition : le prochain
    // message edite l'image courante restauree (Kontext reprend `current`).
    setPrompt('')
    void restoreSessionGallery(session)
  }, [restoreSessionGallery])
  const recallPrompt = useCallback((entry: PromptHistoryEntry) => {
    const sessionId = typeof entry.meta?.sessionId === 'string' ? entry.meta.sessionId : null
    const session = useModuleHistoryStore.getState().openPromptSession('image', entry.prompt, sessionId)
    onImageSessionChange(session)
    if (entry.meta?.style && typeof entry.meta.style === 'string') {
      setStyle(entry.meta.style as FluxStyle)
    }
  }, [onImageSessionChange])
  const removeHistory = useCallback((p: string) => {
    setHistory(removeHistoryEntry('image', p))
  }, [])

  useEffect(() => {
    const id = window.setTimeout(() => {
      const meta = images.map(({ url: _url, ...rest }) => rest)
      setImgDraft('image', { scratch: { gallery: meta } })
    }, 250)
    return () => window.clearTimeout(id)
  }, [images, setImgDraft])

  useEffect(() => {
    let alive = true
    const meta = (imgDraft?.scratch?.gallery as Array<Omit<GeneratedCard, 'url'>> | undefined) ?? []
    if (meta.length === 0) return
    ;(async () => {
      const hydrated: GeneratedCard[] = []
      for (const m of meta) {
        const url = await loadBlobUrl(m.id)
        if (url) hydrated.push({ ...m, url })
      }
      if (alive && hydrated.length > 0) {
        setImages(hydrated)
        setCurrent(hydrated[0])
      }
    })()
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const [resumeBanner, setResumeBanner] = useState<{ minutes: number; text: string } | null>(null)
  useEffect(() => {
    let alive = true
    const raw = (() => { try { return localStorage.getItem('aurora.pendingComfyPrompt.v1') } catch { return null } })()
    if (!raw) return
    let pending: { promptId: string; prompt: string; style: FluxStyle; runSeed: number | null; rotation: number; startedAt: number } | null = null
    try { pending = JSON.parse(raw) } catch { pending = null }
    if (!pending?.promptId) {
      try { localStorage.removeItem('aurora.pendingComfyPrompt.v1') } catch {}
      return
    }
    const elapsedMin = Math.max(0, Math.round((Date.now() - pending.startedAt) / 60_000))
    setResumeBanner({ minutes: elapsedMin, text: pending.prompt })
    const stable = pending
    const controller = new AbortController()
    ;(async () => {
      try {
        const [first] = await waitForComfyOutput(stable.promptId, controller.signal)
        const blob = await comfyuiGetImage(first.filename, first.subfolder)
        if (!alive) return
        if (await imageBlobLooksBlack(blob)) throw new Error('Rendu noir détecté pendant la reprise.')
        const cardId = `img-resume-${Date.now()}`
        const url = await saveBlob(cardId, blob, 'image')
        if (!alive) return
        const card: GeneratedCard = {
          id: cardId, url, prompt: stable.prompt, style: stable.style,
          timestamp: Date.now(), rotation: stable.rotation, seed: stable.runSeed,
        }
        setImages((prev) => [card, ...prev].slice(0, 24))
        setCurrent(card)
        try {
          const currentPending = JSON.parse(localStorage.getItem('aurora.pendingComfyPrompt.v1') || 'null')
          if (currentPending?.promptId === stable.promptId) localStorage.removeItem('aurora.pendingComfyPrompt.v1')
        } catch {}
        setResumeBanner(null)
      } catch (error) {
        if (alive && !controller.signal.aborted) {
          setError(error instanceof Error ? error.message : String(error))
          setResumeBanner(null)
        }
      }
    })()
    return () => { alive = false; controller.abort() }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const [inpaintOpen, setInpaintOpen] = useState(false)
  const [upscaling, setUpscaling] = useState(false)
  const upscaleCurrent = async (scale: 2 | 4 | 8 | 16) => {
    if (!current || upscaling) return
    setUpscaling(true)
    setNotice(
      scale === 16
        ? 'Super-Résolution 16K Ultra-Master (16384px · Pyramide 2 Octaves) en cours…'
        : scale === 8
          ? 'Super-Résolution 8K UHD (8192px) en cours…'
          : `Super-Résolution ${scale}× en cours…`,
    )
    try {
      const mod = await import('../utils/upscaleImage')
      const { url, method, width, height } = await mod.upscaleAuto(current.url, scale)
      const label = scale === 16 ? '16K' : scale === 8 ? '8K' : `x${scale}`
      try {
        const blob = await fetch(url).then((r) => r.blob())
        const newId = `${current.id}-${label}-${method}`
        const savedUrl = await saveBlob(newId, blob, 'image')
        const card: GeneratedCard = { ...current, id: newId, url: savedUrl }
        setImages((prev) => [card, ...prev].slice(0, 24))
        setCurrent(card)
        try {
          const dataUrl = await new Promise<string>((resolve, reject) => {
            const reader = new FileReader()
            reader.onloadend = () => resolve(String(reader.result || ''))
            reader.onerror = reject
            reader.readAsDataURL(blob)
          })
          const bridge = getBridgeUrl()
          const persistResp = await fetch(`${bridge}/api/image/persist`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              filename: `upscale_${label.toLowerCase()}.png`,
              data_url: dataUrl,
              mode: `upscale_${label.toLowerCase()}`,
              is_modification: true,
              prompt: `${current.prompt || 'image'}_${label}`,
              timestamp: Date.now(),
            }),
          })
          if (persistResp.ok) {
            const pData = await persistResp.json().catch(() => null)
            if (pData?.saved_rel) setLastSavedPath(pData.saved_rel as string)
          }
        } catch {}
      } catch {
        const card: GeneratedCard = { ...current, id: `${current.id}-${label}-${method}`, url }
        setImages((prev) => [card, ...prev].slice(0, 24))
        setCurrent(card)
      }
      setNotice(`Super-Résolution ${label} terminée : ${width}×${height} px (${method}) · enregistrée dans output/image/modifications/`)
    } catch (err) {
      console.warn('[upscale]', err)
      setError(err instanceof Error ? err.message : String(err))
    } finally { setUpscaling(false) }
  }

  const [cuttingOut, setCuttingOut] = useState(false)

  const cutoutCurrent = useCallback(async () => {
    if (!current || cuttingOut) return
    setCuttingOut(true)
    setError(null)
    try {
      const srcBlob = await fetch(current.url).then((r) => r.blob())
      const cutout = await requestCutoutBlob(srcBlob, `${current.prompt || 'image'}_cutout`)
      if (!cutout) throw new Error('Le service de détourage PNG (/api/image/cutout) n\'a pas répondu.')
      const newId = `cutout-${Date.now()}`
      const savedUrl = await saveBlob(newId, cutout.blob, 'image')
      const card: GeneratedCard = { ...current, id: newId, url: savedUrl, timestamp: Date.now() }
      setImages((prev) => [card, ...prev].slice(0, 24))
      setCurrent(card)
      if (cutout.savedRel) setLastSavedPath(cutout.savedRel)
      setNotice('Détourage PNG transparent terminé · enregistré dans output/image/cutouts/')
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setCuttingOut(false)
    }
  }, [current, cuttingOut])

  const applyInpaint = async (newUrl: string) => {
    if (!current) return
    const newId = `inpaint-${Date.now()}`
    try {
      const blob = await fetch(newUrl).then((r) => r.blob())
      const savedUrl = await saveBlob(newId, blob, 'image')
      const card: GeneratedCard = { ...current, id: newId, url: savedUrl }
      setImages((prev) => [card, ...prev].slice(0, 24))
      setCurrent(card)
      try {
        const dataUrl = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader()
          reader.onloadend = () => resolve(String(reader.result || ''))
          reader.onerror = reject
          reader.readAsDataURL(blob)
        })
        const bridge = getBridgeUrl()
        const persistResp = await fetch(`${bridge}/api/image/persist`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            filename: 'inpaint_modification.png',
            data_url: dataUrl,
            mode: 'inpaint',
            is_modification: true,
            prompt: `${current.prompt || 'inpaint'}_retouche`,
            timestamp: Date.now(),
          }),
        })
        if (persistResp.ok) {
          const pData = await persistResp.json().catch(() => null)
          if (pData?.saved_rel) setLastSavedPath(pData.saved_rel as string)
        }
      } catch {}
    } catch {
      const card: GeneratedCard = { ...current, id: newId, url: newUrl }
      setImages((prev) => [card, ...prev].slice(0, 24))
      setCurrent(card)
    }
  }

  const [generating, setGenerating] = useState(false)
  const [progress, setProgress] = useState<string>('')
  const [progressPct, setProgressPct] = useState<number>(0)
  const [currentStep, setCurrentStep] = useState<number>(0)
  const [lastSavedPath, setLastSavedPath] = useState<string | null>(null)
  const [lastExpandedNote, setLastExpandedNote] = useState<string | null>(null)
  useGenerationFxEmitter('image', generating, progress || undefined, progressPct > 0 ? progressPct / 100 : undefined)
  useGenerationFxResult('image', generating, current?.url)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const generationLockRef = useRef(false)
  const activeLockTokenRef = useRef<string | null>(null)
  const activeJobIdRef = useRef<string | null>(null)
  const activeProjectFinishRef = useRef<((status: 'completed' | 'failed' | 'stopped') => Promise<void>) | null>(null)

  // demande et format réels montrés par la chambre de diffusion de l'écran de génération
  const fxMetaRef = useRef<{ prompt?: string; aspect?: number; refs?: { url: string; role: string }[] }>({})
  const reportImageStep = useCallback((step: 1 | 2 | 3 | 4 | 5, pct: number, label: string, logLine?: string) => {
    const clampedPct = Math.max(2, Math.min(100, Math.round(pct)))
    const stepPrefix = /^Étape\s+\d\/5/i.test(label) ? label : `Étape ${step}/5 · ${label}`
    setCurrentStep(step)
    setProgressPct(clampedPct)
    setProgress(stepPrefix)
    emitGenerationFx('image', {
      active: true,
      phase: stepPrefix,
      phaseIndex: step - 1,
      progress: clampedPct / 100,
      logLine: logLine ?? stepPrefix,
      prompt: fxMetaRef.current.prompt,
      aspect: fxMetaRef.current.aspect,
      refs: fxMetaRef.current.refs,
    })
    const jobId = activeJobIdRef.current
    const mappedPhase = step <= 2 ? 'prepare' : step <= 4 ? 'generate' : 'cleanup'
    if (jobId) {
      useAppStore.getState().setGenerationJob(jobId, {
        status: 'running',
        phase: mappedPhase,
        progress: clampedPct,
        detail: stepPrefix,
      })
    }
    useAppStore.getState().setRuntimeTask({
      active: true,
      module: 'image',
      phase: mappedPhase,
      detail: stepPrefix,
      progress: clampedPct,
    })
  }, [])

  // Moteur d'édition et de référence : FLUX.2-dev intègre nativement ReferenceLatent
  // + CFGGuider (fidélité identité/composition sans perte). Si un UNET Kontext dédié
  // est en plus présent, il est également détecté.
  const [editEngine, setEditEngine] = useState<'kontext' | 'img2img'>('kontext')
  const kontextRef = useRef<{ checked: boolean; model: string | null }>({ checked: false, model: null })
  const lastEngineRef = useRef<'dev' | 'kontext' | null>(null)
  const detectKontextModel = useCallback(async (): Promise<string | null> => {
    if (kontextRef.current.checked) return kontextRef.current.model
    try {
      const info = await comfyuiRequest('/object_info/UNETLoader') as {
        UNETLoader?: { input?: { required?: { unet_name?: [string[]] } } }
      }
      const names = info?.UNETLoader?.input?.required?.unet_name?.[0]
      const model = resolveKontextModel(Array.isArray(names) ? names : [])
      kontextRef.current = { checked: true, model }
      setEditEngine('kontext')
      return model
    } catch {
      return null
    }
  }, [])
  useEffect(() => { void detectKontextModel() }, [detectKontextModel])

  const uploadReferenceFile = async (file: File) => {
    const { validateImageFile } = await import('../utils/textFileExtract')
    const sizeErr = validateImageFile(file)
    if (sizeErr) { setError(sizeErr); return }
    setRefUploading(true)
    setError(null)
    try {
      const natSize = await readImageBlobDimensions(file)
      const up = await ensureComfyUIRunning()
      if (!up.ok) throw new Error(up.error || 'ComfyUI indisponible')
      const res = await comfyuiUploadImage(file, `ref_${Date.now()}_${file.name}`)
      setRefFilename(res.name)
      setRefPreview(URL.createObjectURL(file))
      setRefNaturalSize(natSize)
      manualDimOverrideRef.current = false
      if (natSize) {
        setDimensionsState('auto_ref')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setRefUploading(false)
    }
  }
  const onUploadReference = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      await uploadReferenceFile(file)
    } finally {
      e.target.value = ''
    }
  }
  const clearReference = () => {
    if (refPreview) URL.revokeObjectURL(refPreview)
    setRefPreview(null)
    setRefFilename(null)
    setRefNaturalSize(null)
    manualDimOverrideRef.current = false
    setDimensionsState((prev) => (prev === 'auto_ref' ? 'square' : prev))
  }

  // v87 : seconde reference (source d'extraction multi-image).
  const uploadSourceFile = async (file: File) => {
    const { validateImageFile } = await import('../utils/textFileExtract')
    const sizeErr = validateImageFile(file)
    if (sizeErr) { setError(sizeErr); return }
    setRefUploading2(true)
    setError(null)
    try {
      const up = await ensureComfyUIRunning()
      if (!up.ok) throw new Error(up.error || 'ComfyUI indisponible')
      const res = await comfyuiUploadImage(file, `src_${Date.now()}_${file.name}`)
      setRefFilename2(res.name)
      setRefPreview2(URL.createObjectURL(file))
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setRefUploading2(false)
    }
  }
  const onUploadSource = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      await uploadSourceFile(file)
    } finally {
      e.target.value = ''
    }
  }
  const clearSource = () => {
    if (refPreview2) URL.revokeObjectURL(refPreview2)
    setRefPreview2(null)
    setRefFilename2(null)
  }

  const { pushMessage } = useModuleHistoryStore()

  const randomImagePreset = useCallback(() => {
    const stylesAvail = getAvailableStyles().map((s) => s.id) as FluxStyle[]
    if (stylesAvail.length === 0) return null
    const nextStyle = pickRandomCreative(stylesAvail, style)
    const nextPrompt = pickRandomCreative(RANDOM_IMAGE_PROMPTS)
    setStyle(nextStyle)
    setPrompt(nextPrompt)
    return { promptOverride: nextPrompt, styleOverride: nextStyle } satisfies QueueImagePromptOptions
  }, [style])

  const queuePrompt = useCallback(async (options: QueueImagePromptOptions = {}) => {
    const text = (options.promptOverride ?? prompt).trim()
    const styleForRun = options.styleOverride ?? style
    if (!text || generationLockRef.current) return
    const lockToken = claimImageGenerationLock(text)
    if (!lockToken) {
      setNotice('Un rendu image est déjà en cours dans Aurora. Utilise le bouton « Arrêter » ou « Reprendre à neuf » pour repartir proprement.')
      return
    }
    activeLockTokenRef.current = lockToken
    const lockHeartbeat = setInterval(() => renewImageGenerationLock(lockToken), 60_000)
    generationLockRef.current = true
    setError(null)
    setNotice(null)
    setLastSavedPath(null)
    setGenerating(true)
    abortRef.current = new AbortController()
    const ac = abortRef.current
    let finalProgressAfterCleanup = ''

    const jobId = `image_${Date.now().toString(36)}`
    activeJobIdRef.current = jobId
    {
      const d = DIMENSIONS[dimensions] || DIMENSIONS.square
      fxMetaRef.current = { prompt: text, aspect: d.w / Math.max(1, d.h), refs: refPreview ? [{ url: refPreview, role: 'reference' }] : undefined }
    }
    const activeFlux2ModelLabel = `${IMAGE_PRIMARY_ENGINE} (${IMAGE_UNET_MODEL})`
    useAppStore.getState().addGenerationJob({
      id: jobId,
      module: 'image',
      title: `Rendu Image FLUX.2-dev (${styleForRun === 'none' ? 'auto' : styleForRun}) — « ${text.slice(0, 80)} »`,
      status: 'running',
      phase: 'prepare',
      progress: 5,
      detail: 'Étape 1/5 · Vérification de ComfyUI & préparation FLUX.2-dev…',
      services: ['comfyui'],
      model: activeFlux2ModelLabel,
      createdAt: Date.now(),
      startedAt: Date.now(),
      finishedAt: null,
      error: null,
      history: [],
    })
    useAppStore.getState().setRuntimeTask({
      active: true,
      module: 'image',
      title: `Image FLUX.2-dev · « ${text.slice(0, 72)} »`,
      phase: 'prepare',
      detail: 'Étape 1/5 · Vérification de ComfyUI & préparation FLUX.2-dev…',
      progress: 5,
      startedAt: Date.now(),
      finishedAt: null,
      services: ['comfyui'],
      error: null,
    })

    // Enregistrement de la mission dans la file d'attente PC (non-bloquant si hors-ligne)
    activeProjectFinishRef.current = null
    void acquireProject(
      {
        request_id: jobId,
        module: 'image',
        title: `Image FLUX.2 · ${text.slice(0, 110)}`,
        model: IMAGE_MODEL_PACK_LABEL,
      },
      (waitMsg) => {
        if (!ac.signal.aborted) {
          reportImageStep(1, 6, waitMsg, waitMsg)
        }
      },
      ac.signal,
    ).then((finishFn) => {
      if (ac.signal.aborted) {
        void finishFn('stopped').catch(() => {})
      } else {
        activeProjectFinishRef.current = finishFn
      }
    }).catch(() => {
      // Ne jamais bloquer le rendu local si l'API /api/projects est indisponible
    })

    reportImageStep(1, 8, 'Analyse du prompt & vérification de ComfyUI (FLUX.2-dev)…', 'Étape 1/5 démarrée : vérification du serveur ComfyUI FLUX.2-dev')

    try {
      const up = await ensureComfyUIRunning()
      if (!up.ok) throw new Error(up.error || 'ComfyUI indisponible')

      const hasExplicitUserReference = Boolean(refFilename || refFilename2)
      const hasReferenceCandidate = Boolean(refFilename || current)
      // l'image affichée du rendu précédent n'est pas une référence jointe : une nouvelle
      // demande d'objet ne la retouche que si elle la désigne (« cette image », « modifie »…)
      const intentExpressions = parseImageIntent(text, {
        hasReference: hasReferenceCandidate,
        hasExplicitReference: hasExplicitUserReference,
        referenceIsPreviousOutput: !refFilename && Boolean(current),
      })
      // La décision création / retouche vient d'une compréhension de la phrase contre ce qui est
      // affiché et les demandes précédentes ; si c'est réellement ambigu, l'écran de génération
      // pose la question. Les expressions ne restent la règle que si le modèle n'a pas pu lire.
      const intentDecision = await deciderIntentImage({
        texte: text,
        intentExpressions,
        contexte: {
          hasDisplayedImage: Boolean(current),
          hasAttachedImage: hasExplicitUserReference,
          previousRequests: useModuleHistoryStore.getState().getRecentMessages('image', 8)
            .filter((m) => m.role === 'user')
            .map((m) => String(m.content).replace(/\[image:[^\]]*\]/g, '').trim().slice(0, 300))
            .filter(Boolean),
        },
        generer: mainModel
          ? async (prompt) => String((await ollamaGenerate(mainModel, prompt, { signal: ac.signal }))?.response ?? '')
          : null,
        demander: async (question, [optionRetouche, optionCreation]) => {
          const pending = fxAsk<string | null>('image', {
            id: `image-intention-${Date.now()}`,
            kind: 'question',
            question,
            options: [optionRetouche, optionCreation],
          })
          if (!pending) return null
          const answer = await pending
          return answer === optionCreation ? 'creation' : answer === optionRetouche ? 'retouche' : null
        },
      })
      const intent = intentDecision.intent
      if (intentDecision.decidePar !== 'expressions' && intentDecision.intent.isEditIntent !== intentExpressions.isEditIntent) {
        reportImageStep(1, 9, intentDecision.intent.isEditIntent
          ? 'Compris comme une retouche de l’image affichée'
          : 'Compris comme une nouvelle image', `décision : ${intentDecision.decidePar}`)
      }
      const effectiveHasReference = Boolean(
        hasExplicitUserReference || (current && (intent.isEditIntent || intent.editMode === 'replicate')),
      )
      const cleanedText = intent.cleanedPrompt
      const activeSessionAtStart = useModuleHistoryStore.getState().getActiveSession('image')
      const previousMessages = useModuleHistoryStore.getState().getRecentMessages('image', 6)
      const conversationContext = effectiveHasReference ? buildImageConversationContext(previousMessages) : ''
      const styleResolution = resolveImageConversationStyle({
        style: styleForRun,
        prompt: text,
        hasReference: effectiveHasReference,
        isEditIntent: intent.isEditIntent,
      })
      const effectiveStyle = styleResolution.style
      const sessionContract = effectiveHasReference
        ? buildImageAutocorrectionContract({
            prompt: text,
            hasReference: effectiveHasReference,
            conversationContext,
          })
        : ''

      // Si une image de référence est présente (reproduction "fais-moi ce personnage"
      // ou modification/changement de style), on extrait ses caractéristiques visuelles
      // réelles via Qwen3-VL 30B avant d'enrichir le prompt pour ne rien halluciner.
      let referenceVisionSummary = ''
      const refUrlForVision = refPreview || (current && (intent.isEditIntent || intent.editMode === 'replicate') ? current.url : null)
      if (refUrlForVision && !ac.signal.aborted) {
        try {
          reportImageStep(1, 12, 'Analyse visuelle haute précision (Qwen3-VL 30B) du sujet de référence…', 'Inspection Qwen3-VL 30B de l’image de référence pour fidélité maximale')
          const refResp = await fetch(refUrlForVision, { signal: ac.signal })
          if (refResp.ok) {
            const refBlob = await refResp.blob()
            const visionRes = await analyzeImage(
              { kind: 'blob', data: refBlob },
              {
                task: 'describe_reference',
                userPrompt: `Exact visual appearance, character traits, outfit, colors, pose, and composition for: ${text}`,
                language: 'fr',
                preferQuality: true,
                signal: ac.signal,
              },
            )
            if (visionRes?.description) {
              referenceVisionSummary = visionRes.description
            }
          }
        } catch {
          // Best-effort vision analysis
        }
      }

      reportImageStep(
        1,
        16,
        'Développement IA du prompt (Qwen3.8-27B · sujet, décor cohérent & lumière)…',
        'Enrichissement intelligent de la demande humaine (aucun fond laissé vide)',
      )
      const humanExpansion = await expandHumanImagePromptWithAI(cleanedText, {
        mode: intent.editMode === 'replicate'
          ? 'replicate'
          : intent.isEditIntent
            ? (styleForRun !== 'none' ? 'style_transfer' : 'edit')
            : 'create',
        requestedStyle: effectiveStyle,
        hasReference: effectiveHasReference,
        referenceVisionSummary,
        conversationContext,
        generateText: mainModel ? (p) => ollamaGenerate(mainModel, p, { signal: ac.signal }) : undefined,
      })
      setLastExpandedNote(humanExpansion.sceneCompletionNote)

      // Création : sujet verrouillé + description contrôlée + demande d'origine ; aucune liste
      // « à éviter » ni consigne de retouche humaine dans le prompt positif (l'encodeur de
      // FLUX.2 les lit comme du contenu : c'est ainsi qu'une personne apparaissait sur un vase).
      const faithful = buildFaithfulCreationPrompt({ request: cleanedText, expanded: humanExpansion.expandedPrompt })
      const workflowPrompt = intent.isEditIntent
        ? [
            humanExpansion.expandedPrompt,
            buildPositiveConstraintBlock(parseBrief(text)),
            sessionContract,
          ].filter(Boolean).join('\n\n')
        : faithful.positive
      if (!intent.isEditIntent) {
        const f = faithful.fidelity
        const lockSummary = [
          f.nounEn ? `objet « ${f.nounEn}${f.shapeEn ? ` en forme de ${f.shapeEn}` : ''} »` : 'sujet libre',
          f.inscriptions.length ? `texte exact ${f.inscriptions.map((t) => `« ${t} »`).join(', ')}` : '',
          f.objectOnly ? 'aucune personne ni animal' : '',
        ].filter(Boolean).join(' · ')
        reportImageStep(1, 18, `Sujet verrouillé : ${lockSummary}`, `Sujet verrouillé avant diffusion : ${lockSummary}${humanExpansion.wasExpandedByAI ? '' : ` — ${humanExpansion.sceneCompletionNote}`}`)
      }

      if (styleResolution.overrideReason) {
        reportImageStep(1, 19, styleResolution.overrideReason, styleResolution.overrideReason)
      }

      const mergedNegative = intent.isEditIntent
        ? buildNegativePrompt(negPrompt, intent.removals)
        : [buildNegativePrompt(negPrompt, intent.removals), ...faithful.negativeTerms].filter(Boolean).join(', ')
      const editDenoise = resolveReferenceDenoise(intent, refDenoise, effectiveStyle)
      const targetToResearch = detectSubjectToResearch(text, intent)

      let activeRefNaturalSize: { width: number; height: number } | null = refNaturalSize
      let groundedReference: {
        filename: string
        denoise?: number
        naturalWidth?: number | null
        naturalHeight?: number | null
      } | null = refFilename
        ? {
            filename: refFilename,
            denoise: intent.isEditIntent ? editDenoise : refDenoise,
            naturalWidth: refNaturalSize?.width ?? null,
            naturalHeight: refNaturalSize?.height ?? null,
          }
        : null

      // Si une référence utilisateur est sélectionnée via refPreview, on s'assure qu'elle est bien présente et valide dans ComfyUI
      if (groundedReference && refPreview) {
        try {
          const resp = await fetch(refPreview, { signal: ac.signal })
          if (resp.ok) {
            const blob = await resp.blob()
            if (!activeRefNaturalSize) {
              activeRefNaturalSize = await readImageBlobDimensions(blob)
            }
            const file = new File([blob], groundedReference.filename || `aurora_user_ref_${Date.now()}.png`, { type: 'image/png' })
            const uploaded = await comfyuiUploadImage(file, groundedReference.filename)
            if (uploaded?.name) {
              groundedReference = {
                filename: uploaded.name,
                denoise: groundedReference.denoise,
                naturalWidth: activeRefNaturalSize?.width ?? null,
                naturalHeight: activeRefNaturalSize?.height ?? null,
              }
            }
          }
        } catch {
          // Si le ré-upload échoue, le backend _sanitize_workflow_load_image_nodes protège l'exécution
        }
      }

      if (!groundedReference && current && (intent.isEditIntent || refFilename2)) {
        try {
          reportImageStep(2, 23, 'Préparation de l’image actuelle comme référence FLUX.2…', 'Étape 2/5 : chargement de l’image courante dans ReferenceLatent FLUX.2')
          const response = await fetch(current.url, { signal: ac.signal })
          if (response.ok) {
            const blob = await response.blob()
            const currentNat = await readImageBlobDimensions(blob)
            if (!activeRefNaturalSize && currentNat) {
              activeRefNaturalSize = currentNat
            }
            const file = new File([blob], `aurora_current_${Date.now()}.png`, { type: blob.type || 'image/png' })
            const uploaded = await comfyuiUploadImage(file)
            if (uploaded?.name) {
              groundedReference = {
                filename: uploaded.name,
                denoise: editDenoise,
                naturalWidth: activeRefNaturalSize?.width ?? null,
                naturalHeight: activeRefNaturalSize?.height ?? null,
              }
              // l'image réellement conditionnée est montrée glissant dans la plaque
              fxMetaRef.current = { ...fxMetaRef.current, refs: [{ url: current.url, role: 'reference' }] }
            }
          }
        } catch {
        }
      }

      // En création pure (!intent.isEditIntent), on n'écrase JAMAIS groundedReference avec une image web
      // (qui transformerait une création libre en img2img à denoise 0.40 ou injecterait un fichier externe non désiré).
      // Seul le mode explicite 'replicate' sans référence fournie cherche une image de référence matricielle vérifiée.
      if (!groundedReference && intent.editMode === 'replicate') {
        try {
          reportImageStep(2, 26, 'Recherche de référence visuelle vérifiée (Qwen3-VL 30B)…', 'Étape 2/5 : recherche de référence visuelle pour reproduction fidèle')
          let foundBlob: Blob | null = null
          const { validateRasterImageBlob, findBestReferenceVisual } = await import('../services/referenceVisualResearch')
          try {
            const { searchReferenceImages } = await import('../services/auroraExtensionBridge')
            const refResult = await searchReferenceImages(cleanedText, { limit: 1, signal: ac.signal })
            if (refResult.ok && refResult.data.length > 0) {
              const response = await fetch(refResult.data[0].url, { signal: ac.signal })
              if (response.ok) {
                foundBlob = await validateRasterImageBlob(await response.blob())
              }
            }
          } catch {}

          if (!foundBlob) {
            const selection = await findBestReferenceVisual({
              prompt: cleanedText,
              model: VISION_HIGH_QUALITY_MODEL,
              queries: [cleanedText],
            })
            if (selection?.blob) foundBlob = await validateRasterImageBlob(selection.blob)
          }

          if (foundBlob) {
            const file = new File([foundBlob], `aurora_ref_${Date.now()}.png`, { type: 'image/png' })
            const uploaded = await comfyuiUploadImage(file)
            if (uploaded?.name) groundedReference = { filename: uploaded.name, denoise: 0.30 }
          }
        } catch {}
      }

      const parsedSeed = seed.trim() ? Number(seed.trim()) : null
      const baseSeed = (parsedSeed !== null && !Number.isNaN(parsedSeed)) ? parsedSeed : null

      let entityClause = ''
      let autoSecondReference: string | null = null
      if (targetToResearch) {
        const target = targetToResearch
        if (target) {
          try {
            const shouldUploadToComfy = Boolean(intent.isEditIntent || intent.editMode === 'replicate')
            const resolved = await resolveSubjectReference(target, {
              fetchReferenceImages: async (queries, profile) => {
                const selections = await findMultipleReferenceVisuals({
                  prompt: profile.subjectLabel,
                  model: VISION_HIGH_QUALITY_MODEL,
                  queries,
                  profile: profile as unknown as ReferenceSearchProfile,
                  maxResults: 3,
                })
                const refs: Array<{ comfyFilename: string | null; blob: Blob; sourceUrl?: string; score?: number }> = []
                for (const selection of selections) {
                  if (!selection?.blob) continue
                  if (shouldUploadToComfy) {
                    try {
                      const file = new File([selection.blob], `autoref_${Date.now()}_${refs.length}.png`, { type: 'image/png' })
                      const up = await comfyuiUploadImage(file)
                      refs.push({ comfyFilename: up?.name ?? null, blob: selection.blob, sourceUrl: selection.pageUrl, score: selection.score })
                    } catch {
                      refs.push({ comfyFilename: null, blob: selection.blob, sourceUrl: selection.pageUrl, score: selection.score })
                    }
                  } else {
                    refs.push({ comfyFilename: null, blob: selection.blob, sourceUrl: selection.pageUrl, score: selection.score })
                  }
                }
                return refs
              },
              fetchReferenceImage: async (queries, profile) => {
                const selection = (await findMultipleReferenceVisuals({
                  prompt: profile.subjectLabel,
                  model: VISION_HIGH_QUALITY_MODEL,
                  queries,
                  profile: profile as unknown as ReferenceSearchProfile,
                  maxResults: 1,
                }))[0]
                if (!selection?.blob) return null
                if (!shouldUploadToComfy) {
                  return { comfyFilename: null, blob: selection.blob, sourceUrl: selection.pageUrl, score: selection.score }
                }
                try {
                  const file = new File([selection.blob], `autoref_${Date.now()}.png`, { type: 'image/png' })
                  const up = await comfyuiUploadImage(file)
                  return { comfyFilename: up?.name ?? null, blob: selection.blob, sourceUrl: selection.pageUrl, score: selection.score }
                } catch {
                  return { comfyFilename: null, blob: selection.blob, sourceUrl: selection.pageUrl, score: selection.score }
                }
              },
              describeReferenceImage: async (ref, t, signal) => {
                if (!ref.blob) return ''
                const res = await analyzeImage(
                  { kind: 'blob', data: ref.blob },
                  { task: 'describe_reference', userPrompt: `the exact visual appearance of ${t.searchLabel || t.subject}`, language: 'fr', preferQuality: true, signal },
                )
                return res?.description ?? ''
              },
              generate: (m, p) => ollamaGenerate(m, p, { signal: ac.signal }),
              textModel: mainModel,
              signal: ac.signal,
              onProgress: setProgress,
            })
            if (resolved.appearanceDescription) entityClause = buildAppearanceClause(target, resolved.appearanceDescription)
            void autoSecondReference
            if (resolved.advisory) setNotice(resolved.advisory)
          } catch {
            // best effort : on continue la generation sans enrichissement
          }
        }
      }

      const effectiveSecondReference = refFilename2 || autoSecondReference
      const injection = Boolean(effectiveSecondReference && groundedReference)
      // Alignement exact avec image_cli.mjs :
      // - `replicate` pur ou `restyle` global utilise FLUX.2-dev + ReferenceLatent haute fidélité + prompt négatif actif.
      // - L'édition localisée (ajout, suppression, remplacement, texte, fond, lumière, pose) ou multi-image passe par Kontext.
      const isPureReplicateOrGlobalRestyle = !injection && (
        intent.editMode === 'replicate' ||
        intent.editMode === 'restyle' ||
        (humanExpansion.intentMode === 'style_transfer' && !['add_element', 'remove_element', 'replace_element', 'background_change', 'text_edit', 'color_lighting', 'repair_cleanup', 'upscale_detail', 'composition_pose'].includes(intent.editMode))
      )
      const wantsKontextEdit = (intent.isEditIntent && !isPureReplicateOrGlobalRestyle) || injection

      const kontextModel = (groundedReference && wantsKontextEdit)
        ? await detectKontextModel()
        : null
      const useKontext = Boolean(kontextModel && groundedReference && wantsKontextEdit)

      let kontextEnglishCore: string | undefined
      if (useKontext) {
        reportImageStep(2, 29, 'Traduction de la demande d’édition (moteur Kontext)…', 'Étape 2/5 : traduction de l’instruction pour Kontext')
        try {
          kontextEnglishCore = await translateEditInstructionToEnglish(text, {
            generate: (m, p) => ollamaGenerate(m, p, { signal: ac.signal }),
            model: mainModel,
            signal: ac.signal,
          })
        } catch {
          kontextEnglishCore = undefined
        }
      }

      let stagedReplacementPlan: ReturnType<typeof buildStagedKontextEditPlan> | null = null
      if (useKontext && groundedReference && shouldUseStagedKontextEditPlan(intent, { rawPrompt: text, injection })) {
        reportImageStep(2, 31, 'Planification multi-étage : suppression, reconstruction, placement…', 'Étape 2/5 : planification multi-étage Kontext')
        let removeEnglishCore: string | undefined
        let addEnglishCore: string | undefined
        try {
          removeEnglishCore = await translateEditInstructionToEnglish(
            `suppression complete de ${intent.removals.join(' et ')}`,
            {
              generate: (m, p) => ollamaGenerate(m, p, { signal: ac.signal }),
              model: mainModel,
              signal: ac.signal,
            },
          )
        } catch {
          removeEnglishCore = undefined
        }
        try {
          addEnglishCore = await translateEditInstructionToEnglish(
            `ajoute ${intent.additions.join(' et ')}`,
            {
              generate: (m, p) => ollamaGenerate(m, p, { signal: ac.signal }),
              model: mainModel,
              signal: ac.signal,
            },
          )
        } catch {
          addEnglishCore = undefined
        }
        stagedReplacementPlan = buildStagedKontextEditPlan({
          rawPrompt: text,
          intent,
          englishCore: kontextEnglishCore,
          removeEnglishCore,
          addEnglishCore,
          entityClause,
        })
      }

      const engine: 'dev' | 'kontext' = useKontext ? 'kontext' : 'dev'
      reportImageStep(2, 34, 'Libération mémoire GPU avant diffusion FLUX.2-dev…', 'Étape 2/5 terminée : bascule VRAM vers ComfyUI FLUX.2-dev')
      await freeGpuBeforeFlux(Array.from(new Set([mainModel, VISION_HIGH_QUALITY_MODEL, VISION_LIVE_MODEL].filter(Boolean))))
      lastEngineRef.current = engine

      try {
        const lastMessage = activeSessionAtStart.messages[activeSessionAtStart.messages.length - 1]
        if (!(lastMessage?.role === 'user' && lastMessage.content.trim() === text)) {
          pushMessage('image', { role: 'user', content: text })
        }
      } catch {
      }

      for (let k = 0; k < batch; k++) {
        if (ac.signal.aborted) break
        const runSeed = baseSeed !== null
          ? (baseSeed + k * 10007) % 1_000_000_000_000_000
          : Math.floor(Math.random() * 900_000_000_000_000) + 100_000_000_000_000 + k * 10007
        const presetDim = DIMENSIONS[dimensions] || DIMENSIONS.square
        const promptExplicitDims = detectPromptExplicitAspectDims(text)
        const manualFixedDims = manualDimOverrideRef.current && dimensions !== 'auto_ref'
        const lockOutputDimensions = Boolean(manualFixedDims || promptExplicitDims)
        const targetCanvas = (() => {
          if (promptExplicitDims) return promptExplicitDims
          if (manualFixedDims) return { width: presetDim.w, height: presetDim.h }
          if (groundedReference && activeRefNaturalSize) {
            return computeAspectPreservingFluxDims(activeRefNaturalSize.width, activeRefNaturalSize.height, 1.048576)
          }
          return { width: presetDim.w, height: presetDim.h }
        })()
        fxMetaRef.current = {
          ...fxMetaRef.current,
          aspect: targetCanvas.width / Math.max(1, targetCanvas.height),
        }
        const wantsMaxQuality = Boolean(
          intent.wantsMaxQuality ||
          effectiveStyle === 'macro_8k' ||
          /\b(qualit[eé]r?\s*max|max\s*qualit[eé]r?|pr[eé]cision\s*max|pixel[\s-]?perfect|8k|16k|ultra[\s-]?hd|masterpiece|chef[\s-]?d['’]?(?:oeuvre|œuvre))\b/i.test(text),
        )
        const effectiveSteps = wantsMaxQuality ? 38 : 34
        const effectiveKontextSteps = wantsMaxQuality ? 32 : 28
        const autoUpscaleTarget = presetDim.upscaleMaxEdge
          ?? ((wantsMaxQuality && effectiveStyle !== 'pixel_art') ? 4096 : null)
        reportImageStep(
          3,
          36,
          batch > 1
            ? `Construction du workflow FLUX.2-dev (${k + 1}/${batch})…`
            : `Construction du workflow FLUX.2-dev (${targetCanvas.width}×${targetCanvas.height}${autoUpscaleTarget ? ` + RealESRGAN ${autoUpscaleTarget}px` : ` · ${effectiveSteps} pas`})…`,
          `Étape 3/5 : lancement du graphe FLUX.2-dev ${targetCanvas.width}×${targetCanvas.height} (seed ${runSeed})`,
        )
        let blob: Blob | null = null
        let comfyFilename: string | undefined
        if (useKontext && groundedReference && kontextModel && stagedReplacementPlan) {
          let activeReferenceFilename = groundedReference.filename
          for (let stageIndex = 0; stageIndex < stagedReplacementPlan.stages.length; stageIndex += 1) {
            const stage = stagedReplacementPlan.stages[stageIndex]
            reportImageStep(
              4,
              81 + stageIndex * 4,
              batch > 1 ? `${stage.progressLabel} (${k + 1}/${batch})` : stage.progressLabel,
              `Étape 4/5 : ${stage.label}`,
            )
            const stageWorkflow = createFluxKontextWorkflow({
              instruction: stage.instruction,
              referenceFilename: activeReferenceFilename,
              secondReferenceFilename: null,
              stitchDirection: 'right',
              unetName: kontextModel,
              filenamePrefix: `aurora_stage_${Date.now()}_${k}_stage${stageIndex + 1}`,
              seed: runSeed !== null ? runSeed + stageIndex : null,
              steps: effectiveKontextSteps,
              width: targetCanvas.width,
              height: targetCanvas.height,
              referenceNaturalWidth: activeRefNaturalSize?.width ?? null,
              referenceNaturalHeight: activeRefNaturalSize?.height ?? null,
              forceTargetDimensions: lockOutputDimensions,
            })
            const queueResponse = await comfyuiQueuePrompt(stageWorkflow)
            const parsed = typeof queueResponse === 'string' ? JSON.parse(queueResponse) : queueResponse
            const promptId = parsed?.prompt_id as string | undefined
            if (!promptId) throw new Error('ComfyUI n\'a pas retourné de prompt_id')
            // l'écran suit ce graphe précis : nœuds réels, pas k/N, étape « Édition Kontext »
            registerComfyRun({ promptId, module: 'image', workflow: stageWorkflow, phaseIndex: 3, batchLabel: batch > 1 ? `${k + 1}/${batch}` : undefined })

            try {
              localStorage.setItem('aurora.pendingComfyPrompt.v1', JSON.stringify({
                promptId,
                prompt: `${text}\n${stage.label}`,
                style: effectiveStyle,
                runSeed: runSeed !== null ? runSeed + stageIndex : null,
                rotation: pickRotation(),
                startedAt: Date.now(),
              }))
            } catch {
            }

            reportImageStep(
              4,
              83 + stageIndex * 4,
              batch > 1 ? `${stage.label} ${k + 1}/${batch} — diffusion en cours…` : `${stage.label} — diffusion en cours…`,
            )
            const filenames = await waitForComfyOutput(promptId, ac.signal)
            const first = filenames[0]
            const stageBlob = await comfyuiGetImage(first.filename, first.subfolder)
            comfyFilename = first.filename
            if (await imageBlobLooksBlack(stageBlob)) {
              throw new Error('Rendu noir detecte pendant le workflow multi-etage Kontext.')
            }
            if (stageIndex < stagedReplacementPlan.stages.length - 1) {
              const stagedFile = new File(
                [stageBlob],
                `aurora_stage_${Date.now()}_${k}_${stageIndex + 1}.png`,
                { type: stageBlob.type || 'image/png' },
              )
              const uploaded = await comfyuiUploadImage(stagedFile)
              if (!uploaded?.name) throw new Error('ComfyUI n\'a pas accepte l\'image intermediaire du workflow multi-etage')
              activeReferenceFilename = uploaded.name
            } else {
              blob = stageBlob
            }
          }
        }

        let pendingPromptId: string | undefined
        if (!blob) {
        const workflow = useKontext && groundedReference && kontextModel
          ? createFluxKontextWorkflow({
              instruction: assembleKontextInstruction({
                rawPrompt: text,
                intent,
                englishCore: kontextEnglishCore,
                entityClause,
                injection,
              }),
              referenceFilename: groundedReference.filename,
              secondReferenceFilename: injection ? effectiveSecondReference : null,
              stitchDirection: 'right',
              unetName: kontextModel,
              filenamePrefix: `aurora_image_${Date.now()}_${k}`,
              seed: runSeed,
              steps: effectiveKontextSteps,
              width: targetCanvas.width,
              height: targetCanvas.height,
              referenceNaturalWidth: activeRefNaturalSize?.width ?? null,
              referenceNaturalHeight: activeRefNaturalSize?.height ?? null,
              forceTargetDimensions: lockOutputDimensions,
            })
          : createFluxWorkflow({
              prompt: [workflowPrompt, entityClause].filter(Boolean).join('\n\n'),
              negativePrompt: mergedNegative,
              style: effectiveStyle,
              width: targetCanvas.width,
              height: targetCanvas.height,
              steps: effectiveSteps,
              filenamePrefix: `aurora_image_${Date.now()}_${k}`,
              referenceImage: groundedReference,
              referenceImage2: effectiveSecondReference ? { filename: effectiveSecondReference } : null,
              seed: runSeed,
              editIntent: intent,
              upscaleTargetMaxEdge: autoUpscaleTarget,
              lockOutputDimensions,
            })

        reportImageStep(
          useKontext ? 4 : 3,
          useKontext ? 81 : 36,
          useKontext
            ? (batch > 1 ? `Édition Kontext ${k + 1}/${batch} — envoi à ComfyUI…` : 'Édition Kontext — envoi du graphe à ComfyUI…')
            : (batch > 1 ? `Diffusion FLUX.2-dev ${k + 1}/${batch} — envoi à ComfyUI…` : 'Diffusion FLUX.2-dev — envoi du graphe à ComfyUI…'),
        )
        const queueResponse = await comfyuiQueuePrompt(workflow)
        const parsed = typeof queueResponse === 'string' ? JSON.parse(queueResponse) : queueResponse
        const promptId = parsed?.prompt_id as string | undefined
        if (!promptId) throw new Error('ComfyUI n\'a pas retourné de prompt_id')
        pendingPromptId = promptId
        // l'écran suit ce graphe précis : file, chargement du modèle, encodage, pas k/N, décodage
        registerComfyRun({ promptId, module: 'image', workflow, phaseIndex: useKontext ? 3 : 2, batchLabel: batch > 1 ? `${k + 1}/${batch}` : undefined })

        try {
          localStorage.setItem('aurora.pendingComfyPrompt.v1', JSON.stringify({
            promptId, prompt: text, style: effectiveStyle, runSeed, rotation: pickRotation(), startedAt: Date.now(),
          }))
        } catch {
        }

        // graphe accepté : la suite (chargement, encodage, pas, décodage) vient des événements ComfyUI
        reportImageStep(
          useKontext ? 4 : 3,
          useKontext ? 81 : 36,
          batch > 1 ? `Graphe ${k + 1}/${batch} accepté par ComfyUI — en attente d’exécution…` : 'Graphe accepté par ComfyUI — en attente d’exécution…',
          `Graphe ComfyUI #${promptId.slice(0, 8)} accepté`,
        )
        const filenames = await waitForComfyOutput(promptId, ac.signal)

        reportImageStep(
          5,
          93,
          batch > 1 ? `Décodage VAE FLUX.2 & récupération de l'image ${k + 1}/${batch}…` : 'Décodage VAE FLUX.2 & contrôle qualité anti-écran-noir…',
          'Étape 5/5 : récupération du PNG haute fidélité et vérification d’intégrité',
        )
        const first = filenames[0]
        blob = await comfyuiGetImage(first.filename, first.subfolder)
        comfyFilename = first.filename
        }
        if (!blob) throw new Error('Aucune image produite par le workflow')
        // v83 : pixel art authentique garanti — FLUX seul produit du pseudo
        // pixel art (grille irreguliere, degrades). Post-process mecanique :
        // downsample grille entiere + palette indexee + upscale nearest.
        if (effectiveStyle === 'pixel_art') {
          try {
            reportImageStep(5, 95, 'Verrouillage pixel art (grille + palette)…', 'Post-traitement grille pixel-art authentique')
            const mod = await import('../utils/pixelArtEnforcer')
            blob = await mod.enforcePixelArtBlob(blob, mod.parsePixelArtOptions(text))
          } catch {
            // jamais bloquer la livraison pour un post-process
          }
        }
        if (await imageBlobLooksBlack(blob)) {
          throw new Error('Rendu noir detecte: ComfyUI a termine sans erreur mais le PNG est inutilisable. Aurora a libere la memoire; relance avec moins de batch/steps ou verifie les logs Comfy.')
        }
        let cutoutSavedRel: string | undefined
        if (intent.wantsCutout) {
          try {
            reportImageStep(5, 96, 'Détourage PNG transparent (CPU)…', 'Étape 5/5 : détourage alpha automatique sur la sortie générée')
            const cutoutRes = await requestCutoutBlob(blob, text, comfyFilename)
            if (cutoutRes?.blob) {
              blob = cutoutRes.blob
              cutoutSavedRel = cutoutRes.savedRel
            }
          } catch {
            // Ne jamais bloquer la livraison finale si le détourage optionnel échoue
          }
        }
        const cardId = `img-${Date.now()}-${k}`
        const url = await saveBlob(cardId, blob, 'image')
        try {
          const pending = JSON.parse(localStorage.getItem('aurora.pendingComfyPrompt.v1') || 'null')
          if (pendingPromptId && pending?.promptId === pendingPromptId) {
            localStorage.removeItem('aurora.pendingComfyPrompt.v1')
          }
        } catch {}
        const card: GeneratedCard = {
          id: cardId, url,
          prompt: text,
          style: effectiveStyle,
          requestedStyle: styleForRun !== effectiveStyle ? styleForRun : undefined,
          styleOverrideReason: styleResolution.overrideReason,
          timestamp: Date.now(),
          rotation: pickRotation(),
          seed: runSeed,
          sessionId: activeSessionAtStart.id,
        }
        setImages((prev) => [card, ...prev].slice(0, 24))
        setCurrent(card)
        void pruneOldBlobs('image', 24)

        try {
          const styleNote = styleForRun !== effectiveStyle ? ` requested_style:${styleForRun} style_override:${effectiveStyle}` : ` style:${effectiveStyle}`
          const overrideNote = styleResolution.overrideReason ? ` reason:${styleResolution.overrideReason}` : ''
          const engineNote = stagedReplacementPlan ? 'kontext-staged' : (useKontext ? 'kontext' : 'img2img')
          pushMessage('image', {
            role: 'assistant',
            content: `[image:${url}][id:${cardId}]${styleNote}${runSeed !== null ? ` seed:${runSeed}` : ''}${intent.isEditIntent ? ` edit:${intent.editMode} engine:${engineNote}` : ''}${overrideNote}`,
            images: [url],
          })
        } catch {
        }

        // Persistance disque séparée : output/image/creations/ (nouvelles images),
        // output/image/modifications/ (retouches, références, inpaint, 4K/8K/16K),
        // ou output/image/cutouts/ (détourage alpha transparent déjà sauvegardé).
        const isModRun = Boolean(intent.isEditIntent || refFilename || refFilename2)
        const targetFolderRel = isModRun ? 'output/image/modifications/' : 'output/image/creations/'
        try {
          if (cutoutSavedRel) {
            setLastSavedPath(cutoutSavedRel)
          } else if (typeof window !== 'undefined' && comfyFilename) {
            const persistContext = (!isTauriRuntime() && isCloudRuntime()) ? 'tunnel' : 'ui'
            const bridge = getBridgeUrl()
            reportImageStep(5, 98, `Sauvegarde dans ${targetFolderRel}…`)
            const persistResp = await fetch(`${bridge}/api/image/persist`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                filename: comfyFilename,
                context: persistContext,
                sessionId: activeSessionAtStart?.id || 'general',
                mode: isModRun ? (intent.editMode || 'modification') : 'creation',
                is_modification: isModRun,
                prompt: text,
                timestamp: Date.now(),
              }),
            })
            if (persistResp.ok) {
              const persistData = await persistResp.json().catch(() => null)
              if (persistData?.saved_rel) {
                setLastSavedPath(persistData.saved_rel as string)
              }
            }
          }
        } catch {
        }
      }

      setProgress('Étape 5/5 · Terminé')
      setProgressPct(100)
      finalProgressAfterCleanup = 'Prêt'
      const activeSession = useModuleHistoryStore.getState().getActiveSession('image')
      setHistory(pushHistory('image', text, { style: effectiveStyle, sessionId: activeSession.id, requestedStyle: styleForRun }))
      if (batch === 1) setPrompt('')
      const finalFolderRel = (intent.isEditIntent || refFilename || refFilename2) ? 'output/image/modifications/' : 'output/image/creations/'
      if (activeJobIdRef.current) {
        useAppStore.getState().setGenerationJob(activeJobIdRef.current, {
          status: 'done',
          phase: 'done',
          progress: 100,
          finishedAt: Date.now(),
          detail: `Étape 5/5 · Image générée et sauvegardée dans ${finalFolderRel}`,
        })
      }
      useAppStore.getState().setRuntimeTask({
        active: false,
        module: 'image',
        phase: 'done',
        detail: 'Image générée avec succès.',
        progress: 100,
        finishedAt: Date.now(),
      })
      const finishOk = activeProjectFinishRef.current as ((status: 'completed' | 'failed' | 'stopped') => Promise<void>) | null
      if (finishOk) {
        void finishOk('completed').catch(() => {})
        activeProjectFinishRef.current = null
      }
    } catch (err) {
      if ((err as Error)?.name === 'AbortError' || ac.signal.aborted) {
        setProgress('Arrêté')
        setProgressPct(0)
        finalProgressAfterCleanup = 'Arrêté'
        if (activeJobIdRef.current) {
          useAppStore.getState().setGenerationJob(activeJobIdRef.current, {
            status: 'cancelled',
            phase: 'done',
            progress: 100,
            finishedAt: Date.now(),
            detail: 'Génération arrêtée par l’utilisateur.',
          })
        }
        useAppStore.getState().resetRuntimeTask()
        const finishStopped = activeProjectFinishRef.current as ((status: 'completed' | 'failed' | 'stopped') => Promise<void>) | null
        if (finishStopped) {
          void finishStopped('stopped').catch(() => {})
          activeProjectFinishRef.current = null
        }
      } else {
        const msg = err instanceof Error ? err.message : String(err)
        setError(msg)
        setProgress('')
        setProgressPct(0)
        if (activeJobIdRef.current) {
          useAppStore.getState().setGenerationJob(activeJobIdRef.current, {
            status: 'error',
            phase: 'error',
            progress: 100,
            finishedAt: Date.now(),
            error: msg,
            detail: msg,
          })
        }
        useAppStore.getState().setRuntimeTask({
          active: false,
          module: 'image',
          phase: 'error',
          detail: msg,
          error: msg,
          finishedAt: Date.now(),
        })
        const finishFailed = activeProjectFinishRef.current as ((status: 'completed' | 'failed' | 'stopped') => Promise<void>) | null
        if (finishFailed) {
          void finishFailed('failed').catch(() => {})
          activeProjectFinishRef.current = null
        }
      }
    } finally {
      // Libérer immédiatement le verrou et l'état UI AVANT le nettoyage mémoire GPU
      // pour que le bouton Arrêter / Reprendre à neuf soit instantané et ne bloque jamais.
      clearInterval(lockHeartbeat)
      releaseImageGenerationLock(lockToken)
      activeLockTokenRef.current = null
      generationLockRef.current = false
      abortRef.current = null
      setGenerating(false)
      setCurrentStep(0)
      setProgress(finalProgressAfterCleanup)
      void freeGpuBeforeFlux(Array.from(new Set([mainModel].filter(Boolean)))).catch(() => {})
    }
  }, [prompt, style, pushMessage, negPrompt, refFilename, refFilename2, refPreview, refDenoise, refNaturalSize, seed, batch, dimensions, current, detectKontextModel, mainModel, reportImageStep])

  const onStop = useCallback(() => {
    abortRef.current?.abort()
    abortRef.current = null
    try { localStorage.removeItem('aurora.pendingComfyPrompt.v1') } catch {}
    setResumeBanner(null)
    if (activeLockTokenRef.current) {
      releaseImageGenerationLock(activeLockTokenRef.current)
      activeLockTokenRef.current = null
    } else {
      try { localStorage.removeItem('aurora.image.lock.v1') } catch {}
    }
    generationLockRef.current = false
    setGenerating(false)
    setCurrentStep(0)
    setProgressPct(0)
    setProgress('Arrêté — prêt à relancer')
    emitGenerationFx('image', { active: false })
    if (activeJobIdRef.current) {
      useAppStore.getState().setGenerationJob(activeJobIdRef.current, {
        status: 'cancelled',
        phase: 'done',
        progress: 100,
        finishedAt: Date.now(),
        detail: 'Génération arrêtée immédiatement par l’utilisateur.',
      })
    }
    useAppStore.getState().resetRuntimeTask()
    const finishStopNow = activeProjectFinishRef.current as ((status: 'completed' | 'failed' | 'stopped') => Promise<void>) | null
    if (finishStopNow) {
      void finishStopNow('stopped').catch(() => {})
      activeProjectFinishRef.current = null
    }
    void comfyuiInterrupt()
  }, [])

  // Écoute le bouton "■ Arrêter la génération" de l'animation plein écran (GenerationFxHost)
  // ainsi que le bouton d'arrêt depuis "Projets et file d'attente" (ProjectsPanel).
  useEffect(() => {
    const onFxStop = (ev: Event) => {
      const mod = (ev as CustomEvent<{ module?: string }>)?.detail?.module
      if (!mod || mod === 'image') {
        onStop()
      }
    }
    window.addEventListener('aurora-fx-stop', onFxStop)
    return () => window.removeEventListener('aurora-fx-stop', onFxStop)
  }, [onStop])

  // "Reprendre à neuf" : arrête tout calcul en cours, purge la file ComfyUI,
  // nettoie les références/erreurs et ouvre une session vierge propre.
  const resetWorkspaceClean = useCallback(() => {
    onStop()
    if (refPreview) URL.revokeObjectURL(refPreview)
    if (refPreview2) URL.revokeObjectURL(refPreview2)
    setRefPreview(null)
    setRefFilename(null)
    setRefNaturalSize(null)
    manualDimOverrideRef.current = false
    setDimensionsState((prev) => (prev === 'auto_ref' ? 'square' : prev))
    setRefPreview2(null)
    setRefFilename2(null)
    setError(null)
    setProgress('')
    setProgressPct(0)
    setCurrentStep(0)
    setLastExpandedNote(null)
    const newSessionId = useModuleHistoryStore.getState().createSession('image')
    const newSession = useModuleHistoryStore.getState().sessions.find((s) => s.id === newSessionId)
    if (newSession) {
      setImages([])
      setCurrent(null)
    }
    setNotice('Atelier remis à neuf : génération précédente interrompue, références nettoyées et dossier unifié (output/image/creations/) prêt.')
  }, [onStop, refPreview, refPreview2])

  const downloadCurrent = useCallback(async () => {
    if (!current) return
    const { downloadImageUniversal } = await import('../utils/imageDownload')
    await downloadImageUniversal(current)
  }, [current])

  const previewIntent: ParsedImageIntent = useMemo(
    () => parseImageIntent(prompt, { hasReference: Boolean(refFilename || current) }),
    [current, prompt, refFilename],
  )
  const previewStyleResolution = useMemo(
    () => resolveImageConversationStyle({
      style,
      prompt,
      hasReference: Boolean(refFilename || current),
      isEditIntent: previewIntent.isEditIntent,
    }),
    [current, prompt, refFilename, style, previewIntent],
  )

  const effectiveDenoise: number | null = useMemo(() => {
    if (!refFilename && !(current && previewIntent.isEditIntent)) return null
    return previewIntent.isEditIntent
      ? resolveReferenceDenoise(previewIntent, refDenoise, previewStyleResolution.style)
      : refDenoise
  }, [current, refFilename, refDenoise, previewStyleResolution.style, previewIntent])

  return {
    who,
    styles,
    prompt, setPrompt,
    negPrompt, setNegPrompt, showNeg, setShowNeg,
    style, setStyle,
    seed, setSeed,
    batch, setBatch,
    dimensions, setDimensions, resolvedDimensions,
    refPreview, refFilename, refDenoise, setRefDenoise, refUploading, refNaturalSize,
    onUploadReference, clearReference,
    uploadReferenceFile,
    // v87 : seconde reference (source d'extraction multi-image)
    refPreview2, refFilename2, refUploading2,
    onUploadSource, clearSource, uploadSourceFile,
    images, current, setCurrent,
    generating, progress, progressPct, currentStep, lastSavedPath, lastExpandedNote,
    error, notice, setNotice,
    queuePrompt, onStop, resetWorkspaceClean,
    randomImagePreset,
    downloadCurrent,
    inpaintOpen, setInpaintOpen, applyInpaint,
    upscaleCurrent, upscaling,
    cutoutCurrent, cuttingOut,
    resumeBanner,
    previewIntent,
    effectiveDenoise,
    styleOverrideReason: previewStyleResolution.overrideReason,
    editEngine,
    history, recallPrompt, removeHistory,
    imageStreak,
    activeImageSession,
    recentImageMessages,
    onImageSessionChange,
  }
}

