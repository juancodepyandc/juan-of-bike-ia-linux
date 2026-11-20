import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Activity,
  Box,
  CheckCircle2,
  Download,
  FolderOpen,
  History,
  Link2,
  Plug,
  Plus,
  RefreshCw,
  Send,
  ShieldCheck,
  Trash2,
  Wrench,
} from 'lucide-react'
import {
  connectDccApp,
  discoverDccApps,
  executeDccTask,
  fetchDccAudit,
  fetchDccStatus,
  installDccApp,
  registerCustomDccApp,
  uninstallDccApp,
  type DccAppInfo,
  type DccAuditChain,
  type DccAuditEntry,
  type DccRuntimeSummary,
  type DccTraceabilitySummary,
} from '../services/dccBridgeService.ts'

export interface DccBridgePanelProps {
  currentModelPath?: string | null
  projectPath?: string
  missionId?: string
  compact?: boolean
  className?: string
  onActionResult?: (result: { appId: string; action: string; ok: boolean; message: string }) => void
}

type CategoryFilter = 'all' | '3d_dcc' | 'game_engine' | 'cad_parametric' | 'other'

const CATEGORY_LABELS: Record<CategoryFilter, string> = {
  all: 'Toutes',
  '3d_dcc': 'DCC 3D',
  game_engine: 'Moteurs Jeu',
  cad_parametric: 'CAO Paramétrique',
  other: '2D / Maillage / Custom',
}

function statusBadge(app: DccAppInfo): { label: string; classes: string } {
  if (app.connected) {
    return {
      label: 'Connecté',
      classes: 'border-emerald-400/40 bg-emerald-400/15 text-emerald-300',
    }
  }
  if (app.installed) {
    return {
      label: 'Installé',
      classes: 'border-sky-400/40 bg-sky-400/15 text-sky-300',
    }
  }
  if (app.connector_ready) {
    return {
      label: 'Pont prêt',
      classes: 'border-amber-400/40 bg-amber-400/15 text-amber-300',
    }
  }
  if (app.portable_install_supported || app.connector_supported) {
    return {
      label: 'Disponible',
      classes: 'border-aurora-border/60 bg-aurora-surface-2/60 text-aurora-text-dim',
    }
  }
  return {
    label: 'Non installé',
    classes: 'border-aurora-border/40 bg-aurora-surface-2/30 text-aurora-text-dim',
  }
}

export default function DccBridgePanel({
  currentModelPath,
  projectPath: initialProjectPath = '',
  missionId,
  compact = false,
  className = '',
  onActionResult,
}: DccBridgePanelProps) {
  const [apps, setApps] = useState<DccAppInfo[]>([])
  const [summary, setSummary] = useState<DccRuntimeSummary | null>(null)
  const [traceability, setTraceability] = useState<DccTraceabilitySummary | null>(null)
  const [auditEntries, setAuditEntries] = useState<DccAuditEntry[]>([])
  const [auditChain, setAuditChain] = useState<DccAuditChain | null>(null)
  const [category, setCategory] = useState<CategoryFilter>('all')
  const [search, setSearch] = useState('')
  const [projectPath, setProjectPath] = useState(initialProjectPath)
  const [loading, setLoading] = useState(false)
  const [busyApp, setBusyApp] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null)
  const [showAudit, setShowAudit] = useState(!compact)
  const [showCustomForm, setShowCustomForm] = useState(false)
  const [customId, setCustomId] = useState('')
  const [customLabel, setCustomLabel] = useState('')
  const [customBinaries, setCustomBinaries] = useState('')
  const [customPort, setCustomPort] = useState('')

  useEffect(() => {
    if (initialProjectPath) {
      setProjectPath(initialProjectPath)
    }
  }, [initialProjectPath])

  const refreshAll = useCallback(async (deepProbe = false) => {
    setLoading(true)
    try {
      const [statusRes, auditRes] = await Promise.all([
        deepProbe ? discoverDccApps({ fast: false, record_audit: false, mission_id: missionId }) : fetchDccStatus(true, missionId),
        fetchDccAudit({ mission_id: missionId, limit: 25 }),
      ])
      if (statusRes.ok) {
        setApps(statusRes.apps || [])
        setSummary(statusRes.summary || null)
        if ('traceability' in statusRes && statusRes.traceability) {
          setTraceability(statusRes.traceability)
        }
      }
      if (auditRes.ok) {
        setAuditEntries(auditRes.entries || [])
        setAuditChain(auditRes.chain || null)
        if (auditRes.summary) {
          setTraceability(auditRes.summary)
        }
      }
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : 'Erreur de chargement du pont DCC',
      })
    } finally {
      setLoading(false)
    }
  }, [missionId])

  useEffect(() => {
    void refreshAll(false)
  }, [refreshAll])

  const notify = useCallback(
    (appId: string, action: string, ok: boolean, message: string) => {
      setFeedback({ ok, text: message })
      onActionResult?.({ appId, action, ok, message })
    },
    [onActionResult],
  )

  const handleConnect = useCallback(
    async (app: DccAppInfo) => {
      setBusyApp(app.app_id)
      try {
        const res = await connectDccApp({
          app_id: app.app_id,
          project_path: projectPath.trim() || undefined,
          launch_live: app.app_id === 'blender' && app.installed && !app.connected,
          mission_id: missionId,
        })
        const deployedCount = res.connector?.deployed_files?.length ?? 0
        const msg = res.ok
          ? `${app.label} connecté${deployedCount ? ` (${deployedCount} fichier(s) pont déployé(s))` : ''}.`
          : (res.error || `Échec connexion ${app.label}`)
        notify(app.app_id, 'connect', Boolean(res.ok), msg)
        await refreshAll(false)
      } catch (err) {
        notify(app.app_id, 'connect', false, err instanceof Error ? err.message : 'Erreur connexion')
      } finally {
        setBusyApp(null)
      }
    },
    [missionId, notify, projectPath, refreshAll],
  )

  const handleExportModel = useCallback(
    async (app: DccAppInfo) => {
      if (!currentModelPath) return
      setBusyApp(app.app_id)
      try {
        const res = await executeDccTask({
          app_id: app.app_id,
          task: 'import_model',
          input_path: currentModelPath,
          project_path: projectPath.trim() || undefined,
          payload: {
            action: 'import_model',
            input_path: currentModelPath,
          },
          mission_id: missionId,
        })
        const msg = res.ok
          ? `Modèle envoyé vers ${app.label} (${res.mode || 'cli'}).`
          : (res.error || `Pont préparé pour ${app.label}`)
        notify(app.app_id, 'execute', Boolean(res.ok), msg)
        await refreshAll(false)
      } catch (err) {
        notify(app.app_id, 'execute', false, err instanceof Error ? err.message : 'Erreur export DCC')
      } finally {
        setBusyApp(null)
      }
    },
    [currentModelPath, missionId, notify, projectPath, refreshAll],
  )

  const handleInstall = useCallback(
    async (app: DccAppInfo) => {
      setBusyApp(app.app_id)
      try {
        const connectorOnly = !app.portable_install_supported || app.requires_vendor_hub
        const res = await installDccApp({
          app_id: app.app_id,
          connector_only: connectorOnly,
          project_path: projectPath.trim() || undefined,
          mission_id: missionId,
        })
        const msg = res.ok
          ? connectorOnly
            ? `Pont ${app.label} déployé (${res.engine_binary_status || 'connector_only'}).`
            : `${app.label} installé en espace utilisateur (${res.version || 'OK'}).`
          : (res.error || `Échec installation ${app.label}`)
        notify(app.app_id, 'install', Boolean(res.ok), msg)
        await refreshAll(false)
      } catch (err) {
        notify(app.app_id, 'install', false, err instanceof Error ? err.message : 'Erreur installation')
      } finally {
        setBusyApp(null)
      }
    },
    [missionId, notify, projectPath, refreshAll],
  )

  const handleUninstall = useCallback(
    async (app: DccAppInfo) => {
      setBusyApp(app.app_id)
      try {
        const res = await uninstallDccApp(app.app_id, {
          purge_connector: true,
          mission_id: missionId,
        })
        const msg = res.ok
          ? `${app.label} désinstallé proprement.`
          : (res.error || `Désinstallation refusée pour ${app.label}`)
        notify(app.app_id, 'uninstall', Boolean(res.ok), msg)
        await refreshAll(false)
      } catch (err) {
        notify(app.app_id, 'uninstall', false, err instanceof Error ? err.message : 'Erreur désinstallation')
      } finally {
        setBusyApp(null)
      }
    },
    [missionId, notify, refreshAll],
  )

  const handleRegisterCustom = useCallback(
    async (evt: React.FormEvent) => {
      evt.preventDefault()
      if (!customId.trim() || !customLabel.trim()) return
      setBusyApp('custom_register')
      try {
        const portNum = customPort.trim() ? Number(customPort.trim()) : undefined
        const res = await registerCustomDccApp({
          app_id: customId.trim().toLowerCase(),
          label: customLabel.trim(),
          binaries: customBinaries.split(',').map((s) => s.trim()).filter(Boolean),
          default_port: Number.isFinite(portNum) ? portNum : undefined,
          protocol: portNum ? 'http' : 'cli',
          mission_id: missionId,
        })
        if (res.ok) {
          setCustomId('')
          setCustomLabel('')
          setCustomBinaries('')
          setCustomPort('')
          setShowCustomForm(false)
          notify(customId.trim(), 'register', true, `Adaptateur custom ${customLabel.trim()} enregistré.`)
          await refreshAll(false)
        } else {
          notify('custom', 'register', false, res.error || 'Erreur enregistrement')
        }
      } catch (err) {
        notify('custom', 'register', false, err instanceof Error ? err.message : 'Erreur enregistrement')
      } finally {
        setBusyApp(null)
      }
    },
    [customBinaries, customId, customLabel, customPort, missionId, notify, refreshAll],
  )

  const filteredApps = useMemo(() => {
    const q = search.trim().toLowerCase()
    return apps.filter((app) => {
      if (category === 'other') {
        if (app.category === '3d_dcc' || app.category === 'game_engine' || app.category === 'cad_parametric') {
          return false
        }
      } else if (category !== 'all' && app.category !== category) {
        return false
      }
      if (!q) return true
      return (
        app.app_id.toLowerCase().includes(q) ||
        app.label.toLowerCase().includes(q) ||
        app.description.toLowerCase().includes(q) ||
        app.capabilities.some((c) => c.toLowerCase().includes(q))
      )
    })
  }, [apps, category, search])

  return (
    <div
      className={`rounded-2xl border border-aurora-border/60 bg-aurora-surface/80 p-4 text-aurora-text backdrop-blur-md ${className}`}
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-aurora-border/40 pb-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-aurora-accent/15 text-aurora-accent">
            <Plug className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-sm font-semibold tracking-tight text-aurora-text">
              Pont Universel DCC & Moteurs 3D
            </h3>
            <p className="text-[11px] text-aurora-text-dim">
              {summary ? summary.detail : 'Détection Blender, Unity, Unreal, Fusion 360, FreeCAD, Godot, OpenSCAD…'}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowCustomForm((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-aurora-border/60 bg-aurora-surface-2/60 px-2.5 py-1.5 text-xs text-aurora-text hover:border-aurora-accent/50 transition-colors"
          >
            <Plus className="h-3.5 w-3.5 text-aurora-accent" />
            App custom
          </button>
          <button
            type="button"
            onClick={() => setShowAudit((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-aurora-border/60 bg-aurora-surface-2/60 px-2.5 py-1.5 text-xs text-aurora-text hover:border-aurora-accent/50 transition-colors"
          >
            <History className="h-3.5 w-3.5 text-aurora-accent" />
            Traçabilité ({auditEntries.length})
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={() => void refreshAll(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-aurora-accent/40 bg-aurora-accent/15 px-2.5 py-1.5 text-xs font-medium text-aurora-accent hover:bg-aurora-accent/25 disabled:opacity-50 transition-colors"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Scanner
          </button>
        </div>
      </div>

      {/* Traceability banner */}
      {traceability && (
        <div
          className={`mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs ${
            traceability.used_any
              ? 'border-emerald-400/30 bg-emerald-400/10 text-emerald-200'
              : 'border-aurora-border/40 bg-aurora-surface-2/40 text-aurora-text-dim'
          }`}
        >
          <span className="flex items-center gap-2">
            <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-aurora-accent" />
            <span>{traceability.message_fr}</span>
          </span>
          {auditChain && (
            <span className="rounded-full border border-aurora-border/50 bg-aurora-surface/70 px-2 py-0.5 text-[10px] font-mono">
              Chaîne SHA-256 : {auditChain.valid ? `valide (${auditChain.count})` : 'altérée'}
            </span>
          )}
        </div>
      )}

      {/* Feedback banner */}
      {feedback && (
        <div
          className={`mt-2 rounded-xl border px-3 py-2 text-xs ${
            feedback.ok
              ? 'border-emerald-400/30 bg-emerald-500/10 text-emerald-200'
              : 'border-amber-400/30 bg-amber-500/10 text-amber-200'
          }`}
        >
          {feedback.text}
        </div>
      )}

      {/* Custom app registration form */}
      {showCustomForm && (
        <form
          onSubmit={handleRegisterCustom}
          className="mt-3 grid gap-2 rounded-xl border border-aurora-border/50 bg-aurora-surface-2/50 p-3 sm:grid-cols-4"
        >
          <input
            type="text"
            value={customId}
            onChange={(e) => setCustomId(e.target.value)}
            placeholder="ID (ex: zbrush)"
            className="rounded-lg border border-aurora-border/60 bg-aurora-surface px-2.5 py-1.5 text-xs text-aurora-text outline-none focus:border-aurora-accent"
            required
          />
          <input
            type="text"
            value={customLabel}
            onChange={(e) => setCustomLabel(e.target.value)}
            placeholder="Nom (ex: Maxon ZBrush)"
            className="rounded-lg border border-aurora-border/60 bg-aurora-surface px-2.5 py-1.5 text-xs text-aurora-text outline-none focus:border-aurora-accent"
            required
          />
          <input
            type="text"
            value={customBinaries}
            onChange={(e) => setCustomBinaries(e.target.value)}
            placeholder="Binaires (ex: ZBrush,zbrush)"
            className="rounded-lg border border-aurora-border/60 bg-aurora-surface px-2.5 py-1.5 text-xs text-aurora-text outline-none focus:border-aurora-accent"
          />
          <div className="flex gap-2">
            <input
              type="number"
              value={customPort}
              onChange={(e) => setCustomPort(e.target.value)}
              placeholder="Port RPC"
              className="w-24 rounded-lg border border-aurora-border/60 bg-aurora-surface px-2.5 py-1.5 text-xs text-aurora-text outline-none focus:border-aurora-accent"
            />
            <button
              type="submit"
              disabled={busyApp === 'custom_register'}
              className="flex-1 rounded-lg bg-aurora-accent px-3 py-1.5 text-xs font-medium text-slate-950 hover:opacity-90 disabled:opacity-50"
            >
              Ajouter
            </button>
          </div>
        </form>
      )}

      {/* Controls: Project Path + Category Tabs + Search */}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1">
          {(Object.keys(CATEGORY_LABELS) as CategoryFilter[]).map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => setCategory(key)}
              className={`rounded-lg px-2.5 py-1 text-[11px] font-medium transition-colors ${
                category === key
                  ? 'bg-aurora-accent/20 text-aurora-accent border border-aurora-accent/40'
                  : 'border border-aurora-border/40 bg-aurora-surface-2/40 text-aurora-text-dim hover:text-aurora-text'
              }`}
            >
              {CATEGORY_LABELS[key]}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 rounded-lg border border-aurora-border/50 bg-aurora-surface-2/50 px-2.5 py-1">
            <FolderOpen className="h-3.5 w-3.5 text-aurora-text-dim" />
            <input
              type="text"
              value={projectPath}
              onChange={(e) => setProjectPath(e.target.value)}
              placeholder="Dossier projet Unity/UE5/Godot/Fusion (optionnel)"
              className="w-56 bg-transparent text-[11px] text-aurora-text outline-none placeholder:text-aurora-text-dim/70"
            />
          </div>
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filtrer..."
            className="w-36 rounded-lg border border-aurora-border/50 bg-aurora-surface-2/50 px-2.5 py-1 text-[11px] text-aurora-text outline-none focus:border-aurora-accent"
          />
        </div>
      </div>

      {/* App Cards Grid */}
      <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {filteredApps.map((app) => {
          const badge = statusBadge(app)
          const isBusy = busyApp === app.app_id
          return (
            <div
              key={app.app_id}
              className="flex flex-col justify-between gap-2.5 rounded-xl border border-aurora-border/50 bg-aurora-surface-2/40 p-3"
            >
              <div className="space-y-1.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Box className="h-4 w-4 shrink-0 text-aurora-accent" />
                    <div>
                      <div className="text-xs font-semibold text-aurora-text">{app.label}</div>
                      <div className="text-[10px] font-mono text-aurora-text-dim">
                        {app.app_id} · {app.protocol}
                        {app.port ? ` :${app.port}` : ''}
                      </div>
                    </div>
                  </div>
                  <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${badge.classes}`}>
                    {badge.label}
                  </span>
                </div>

                <p className="text-[11px] leading-snug text-aurora-text-dim">{app.description}</p>

                <div className="flex flex-wrap gap-1">
                  {app.version && (
                    <span className="rounded bg-aurora-surface px-1.5 py-0.5 text-[10px] font-mono text-aurora-text">
                      v{app.version}
                    </span>
                  )}
                  {app.managed_by_aurora && (
                    <span className="rounded border border-emerald-400/30 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] text-emerald-300">
                      Géré par Aurora
                    </span>
                  )}
                  {app.requires_vendor_hub && !app.installed && (
                    <span className="rounded border border-amber-400/30 bg-amber-500/10 px-1.5 py-0.5 text-[10px] text-amber-200">
                      Hub éditeur requis
                    </span>
                  )}
                  {app.is_custom && (
                    <span className="rounded border border-purple-400/30 bg-purple-500/10 px-1.5 py-0.5 text-[10px] text-purple-200">
                      Custom
                    </span>
                  )}
                </div>

                {app.binary_path && (
                  <div className="truncate rounded bg-aurora-surface/80 px-2 py-1 text-[10px] font-mono text-aurora-text-dim" title={app.binary_path}>
                    {app.binary_path}
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-aurora-border/30">
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => void handleConnect(app)}
                  className="inline-flex items-center gap-1 rounded-lg border border-aurora-border/60 bg-aurora-surface px-2 py-1 text-[11px] text-aurora-text hover:border-aurora-accent/60 disabled:opacity-50"
                >
                  <Link2 className="h-3 w-3 text-aurora-accent" />
                  Connecter
                </button>

                {currentModelPath && (
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => void handleExportModel(app)}
                    className="inline-flex items-center gap-1 rounded-lg border border-aurora-accent/40 bg-aurora-accent/15 px-2 py-1 text-[11px] font-medium text-aurora-accent hover:bg-aurora-accent/25 disabled:opacity-50"
                  >
                    <Send className="h-3 w-3" />
                    Exporter modèle
                  </button>
                )}

                {(!app.installed || !app.connector_ready) && (app.portable_install_supported || app.connector_supported) && (
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => void handleInstall(app)}
                    className="inline-flex items-center gap-1 rounded-lg border border-sky-400/40 bg-sky-400/10 px-2 py-1 text-[11px] text-sky-200 hover:bg-sky-400/20 disabled:opacity-50"
                  >
                    {app.portable_install_supported && !app.requires_vendor_hub ? (
                      <>
                        <Download className="h-3 w-3" />
                        Installer
                      </>
                    ) : (
                      <>
                        <Wrench className="h-3 w-3" />
                        Déployer pont
                      </>
                    )}
                  </button>
                )}

                {app.managed_by_aurora && (
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => void handleUninstall(app)}
                    className="inline-flex items-center gap-1 rounded-lg border border-rose-400/40 bg-rose-500/10 px-2 py-1 text-[11px] text-rose-200 hover:bg-rose-500/20 disabled:opacity-50"
                  >
                    <Trash2 className="h-3 w-3" />
                    Désinstaller
                  </button>
                )}
              </div>
            </div>
          )
        })}
      </div>

      {/* Live AI Usage Audit Log */}
      {showAudit && (
        <div className="mt-4 rounded-xl border border-aurora-border/50 bg-aurora-surface-2/40 p-3">
          <div className="mb-2 flex items-center justify-between">
            <h4 className="flex items-center gap-1.5 text-xs font-semibold text-aurora-text">
              <Activity className="h-3.5 w-3.5 text-aurora-accent" />
              Historique d’utilisation IA (journal SHA-256)
            </h4>
            <span className="text-[10px] text-aurora-text-dim">
              {auditEntries.length} entrée(s) récente(s)
            </span>
          </div>
          {auditEntries.length === 0 ? (
            <p className="text-[11px] text-aurora-text-dim">
              Aucune utilisation externe enregistrée pour le moment.
            </p>
          ) : (
            <ul className="max-h-48 space-y-1.5 overflow-y-auto pr-1">
              {[...auditEntries].reverse().map((entry) => (
                <li
                  key={`${entry.seq}-${entry.entry_sha256}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-aurora-border/30 bg-aurora-surface/60 px-2.5 py-1.5 text-[11px]"
                >
                  <span className="flex items-center gap-2">
                    <CheckCircle2
                      className={`h-3.5 w-3.5 shrink-0 ${entry.ok ? 'text-emerald-400' : 'text-amber-400'}`}
                    />
                    <span className="font-semibold text-aurora-text">{entry.label}</span>
                    <span className="rounded bg-aurora-surface-2 px-1.5 py-0.5 font-mono text-[10px] text-aurora-accent">
                      {entry.event_type}:{entry.action}
                    </span>
                    {entry.version && (
                      <span className="text-[10px] text-aurora-text-dim">v{entry.version}</span>
                    )}
                  </span>
                  <span className="font-mono text-[10px] text-aurora-text-dim">
                    #{entry.seq} · {entry.iso_ts}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
