import { getBridgeUrl } from '../utils/runtime.ts'

export type DccAppStatus =
  | 'connected'
  | 'installed'
  | 'connector_ready'
  | 'installable_portable'
  | 'connector_deployable'
  | 'not_installed'

export interface DccAppInfo {
  app_id: string
  label: string
  category: string
  description: string
  protocol: string
  capabilities: string[]
  formats: string[]
  status: DccAppStatus
  installed: boolean
  connected: boolean
  connector_ready: boolean
  connectors: string[]
  managed_by_aurora: boolean
  install_mode: string | null
  engine_binary_status: string
  requires_vendor_hub: boolean
  portable_install_supported: boolean
  connector_supported: boolean
  binary_path: string | null
  binary_origin: string
  version: string | null
  port: number | null
  health: Record<string, unknown> | null
  is_custom: boolean
}

export interface DccRuntimeSummary {
  total_catalog: number
  available_count: number
  connected_count: number
  connector_ready_count: number
  installed_apps: string[]
  connected_apps: string[]
  primary_path: string | null
  detail: string
}

export interface DccTraceabilityUsedApp {
  app_id: string
  label: string
  version: string | null
  binary_path: string | null
  actions: string[]
  installed_by_aurora: boolean
  uninstalled_after: boolean
  connector_deployed: boolean
  used_in_execution: boolean
}

export interface DccTraceabilitySummary {
  used_any: boolean
  used_apps: DccTraceabilityUsedApp[]
  lifecycle_actions: Array<{
    event_type: string
    app_id: string
    label: string
    version: string | null
    ok: boolean
    ts: number
    details: Record<string, unknown>
  }>
  message_fr: string
  mission_id?: string | null
}

export interface DccAuditEntry {
  seq: number
  ts: number
  iso_ts: string
  event_type: string
  app_id: string
  label: string
  action: string
  version: string | null
  binary_path: string | null
  mission_id: string | null
  ok: boolean
  details: Record<string, unknown>
  prev_sha256: string
  entry_sha256: string
}

export interface DccAuditChain {
  valid: boolean
  count: number
  errors: string[]
  head_sha256?: string
}

export interface DccStatusResponse {
  ok: boolean
  apps: DccAppInfo[]
  summary: DccRuntimeSummary
  traceability: DccTraceabilitySummary
}

export interface DccDiscoverResponse {
  ok: boolean
  apps: DccAppInfo[]
  discovered_count: number
  summary: DccRuntimeSummary
  error?: string
}

export interface DccConnectRequest {
  app_id: string
  project_path?: string
  port?: number
  launch_live?: boolean
  mission_id?: string
}

export interface DccConnectResponse {
  ok: boolean
  app_id: string
  label?: string
  installed?: boolean
  binary_path?: string | null
  version?: string | null
  engine_binary_status?: string
  port?: number | null
  live_health?: Record<string, unknown> | null
  connector?: {
    ok: boolean
    deployed_files: string[]
  } | null
  launched_pid?: number | null
  error?: string
}

export interface DccExecuteRequest {
  app_id: string
  task: string
  payload?: Record<string, unknown>
  project_path?: string
  input_path?: string
  output_path?: string
  ephemeral?: boolean
  keep_installed?: boolean
  install_kwargs?: Record<string, unknown>
  mission_id?: string
}

export interface DccExecuteResponse {
  ok: boolean
  app_id?: string
  task?: string
  mode?: string
  exit_code?: number
  stdout?: string
  stderr?: string
  response?: Record<string, unknown>
  deployed_files?: string[]
  engine_binary_status?: string
  ephemeral_lifecycle?: {
    ephemeral: boolean
    installed_during_task: boolean
    uninstalled_after: boolean
  }
  error?: string
}

export interface DccInstallRequest {
  app_id: string
  connector_only?: boolean
  project_path?: string
  archive_url?: string
  archive_path?: string
  sha256?: string
  version?: string
  force?: boolean
  mission_id?: string
}

export interface DccInstallResponse {
  ok: boolean
  app_id: string
  install_mode?: string
  managed_by_aurora?: boolean
  already_installed?: boolean
  binary_path?: string | null
  version?: string | null
  engine_binary_status?: string
  connectors?: string[]
  symlinks?: string[]
  error?: string
}

export interface DccUninstallResponse {
  ok: boolean
  app_id: string
  refused?: boolean
  removed_symlinks?: string[]
  removed_connectors?: string[]
  verified_removed?: boolean
  error?: string
}

export interface DccAuditResponse {
  ok: boolean
  entries: DccAuditEntry[]
  chain: DccAuditChain
  chain_valid: boolean
  summary: DccTraceabilitySummary
  error?: string
}

export interface DccRegisterCustomRequest {
  app_id: string
  label: string
  binaries?: string[]
  category?: string
  cli_template?: string[]
  default_port?: number
  protocol?: string
  capabilities?: string[]
  formats?: string[]
  description?: string
  mission_id?: string
}

function apiUrl(path: string): string {
  return `${getBridgeUrl()}/api/dcc${path}`
}

async function parseJson<T>(resp: Response): Promise<T> {
  const text = await resp.text()
  try {
    return JSON.parse(text) as T
  } catch {
    throw new Error(`Invalid JSON from DCC bridge (HTTP ${resp.status}): ${text.slice(0, 200)}`)
  }
}

export async function fetchDccCatalog(): Promise<{ ok: boolean; count: number; apps: Array<Record<string, unknown>> }> {
  const resp = await fetch(apiUrl('/catalog'))
  return parseJson(resp)
}

export async function fetchDccStatus(fast = true, missionId?: string): Promise<DccStatusResponse> {
  const params = new URLSearchParams({ fast: fast ? '1' : '0' })
  if (missionId) params.set('mission_id', missionId)
  const resp = await fetch(apiUrl(`/status?${params.toString()}`))
  return parseJson(resp)
}

export async function discoverDccApps(options: {
  app_ids?: string[]
  fast?: boolean
  record_audit?: boolean
  mission_id?: string
} = {}): Promise<DccDiscoverResponse> {
  const resp = await fetch(apiUrl('/discover'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(options),
  })
  return parseJson(resp)
}

export async function connectDccApp(request: DccConnectRequest): Promise<DccConnectResponse> {
  const resp = await fetch(apiUrl('/connect'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  return parseJson(resp)
}

export async function executeDccTask(request: DccExecuteRequest): Promise<DccExecuteResponse> {
  const resp = await fetch(apiUrl('/execute'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  return parseJson(resp)
}

export async function installDccApp(request: DccInstallRequest): Promise<DccInstallResponse> {
  const resp = await fetch(apiUrl('/install'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  return parseJson(resp)
}

export async function uninstallDccApp(
  appId: string,
  options: { purge_connector?: boolean; mission_id?: string } = {},
): Promise<DccUninstallResponse> {
  const resp = await fetch(apiUrl('/uninstall'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      app_id: appId,
      purge_connector: options.purge_connector ?? true,
      mission_id: options.mission_id,
    }),
  })
  return parseJson(resp)
}

export async function fetchDccAudit(options: {
  mission_id?: string
  since_ts?: number
  limit?: number
} = {}): Promise<DccAuditResponse> {
  const params = new URLSearchParams()
  if (options.mission_id) params.set('mission_id', options.mission_id)
  if (typeof options.since_ts === 'number') params.set('since_ts', String(options.since_ts))
  if (typeof options.limit === 'number') params.set('limit', String(options.limit))
  const qs = params.toString()
  const resp = await fetch(apiUrl(`/audit${qs ? `?${qs}` : ''}`))
  return parseJson(resp)
}

export async function registerCustomDccApp(
  request: DccRegisterCustomRequest,
): Promise<{ ok: boolean; app?: Record<string, unknown>; error?: string }> {
  const resp = await fetch(apiUrl('/register'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  return parseJson(resp)
}
