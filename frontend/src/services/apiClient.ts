import type {
  AutoModeStatus,
  BatchIngestResponse,
  DashboardSnapshotResponse,
  DeviceCreatePayload,
  DeviceDetail,
  DeviceItem,
  DeviceListResponse,
  DeviceProvisionResponse,
  DeviceUpdatePayload,
  EventHistoryResponse,
  EventIngestOutcome,
  EventIngestPayload,
  HealthReadyResponse,
  IncidentDetail,
  IncidentItem,
  IncidentListResponse,
  LocationItem,
  OperatorItem,
  QueueMetricsResponse,
  RuleCreatePayload,
  RuleItem,
} from '../types/api'

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ||
  (import.meta.env.VITE_API_HOST ? `https://${import.meta.env.VITE_API_HOST}` : 'http://localhost:8000')
const OPERATOR_STORAGE_KEY = 'frostwatch_operator_login'

export function getActiveOperatorLogin(): string {
  return localStorage.getItem(OPERATOR_STORAGE_KEY) || 'sys.admin'
}

export function setActiveOperatorLogin(login: string): void {
  localStorage.setItem(OPERATOR_STORAGE_KEY, login)
}

function formatErrorDetail(detail: unknown, status: number): string {
  if (typeof detail === 'string' && detail.trim()) return detail
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (item && typeof item === 'object') {
          const rec = item as { loc?: unknown[]; msg?: string }
          const loc = Array.isArray(rec.loc) ? rec.loc.join('.') : ''
          return loc && rec.msg ? `${loc}: ${rec.msg}` : rec.msg || JSON.stringify(item)
        }
        return String(item)
      })
      .join('; ')
  }
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  return `Request failed with HTTP ${status}`
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const { headers: customHeaders, ...restInit } = init ?? {}
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...restInit,
    headers: {
      'Content-Type': 'application/json',
      'X-Operator-Login': getActiveOperatorLogin(),
      ...(customHeaders ?? {}),
    },
  })

  if (!response.ok) {
    let message = `Request failed with HTTP ${response.status}`
    try {
      const errBody = (await response.json()) as { detail?: unknown }
      if (errBody.detail !== undefined) {
        message = formatErrorDetail(errBody.detail, response.status)
      }
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(message)
  }

  return response.json() as Promise<T>
}

export const apiClient = {
  getReadyHealth: () => requestJson<HealthReadyResponse>('/health/ready'),
  getOperators: () => requestJson<OperatorItem[]>('/api/v1/operators'),
  getLocations: () => requestJson<LocationItem[]>('/api/v1/locations'),
  getDevices: (params?: {
    location_id?: string
    category?: string
    status?: string
    search?: string
  }) => {
    const query = new URLSearchParams()
    if (params?.location_id) query.set('location_id', params.location_id)
    if (params?.category) query.set('category', params.category)
    if (params?.status) query.set('status', params.status)
    if (params?.search) query.set('search', params.search)
    const qs = query.toString()
    return requestJson<DeviceListResponse>(`/api/v1/devices${qs ? `?${qs}` : ''}`)
  },
  getDeviceDetail: (deviceId: string) =>
    requestJson<DeviceDetail>(`/api/v1/devices/${encodeURIComponent(deviceId)}`),
  createDevice: (payload: DeviceCreatePayload) =>
    requestJson<DeviceProvisionResponse>('/api/v1/devices', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateDevice: (deviceId: string, payload: DeviceUpdatePayload) =>
    requestJson<DeviceItem>(`/api/v1/devices/${encodeURIComponent(deviceId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  ingestEvent: (deviceKey: string, deviceSecret: string, payload: EventIngestPayload) =>
    requestJson<EventIngestOutcome>('/api/v1/events', {
      method: 'POST',
      headers: {
        'X-Device-Key': deviceKey,
        'X-Device-Secret': deviceSecret,
      },
      body: JSON.stringify(payload),
    }),
  ingestBatch: (deviceKey: string, deviceSecret: string, events: EventIngestPayload[]) =>
    requestJson<BatchIngestResponse>('/api/v1/events/batch', {
      method: 'POST',
      headers: {
        'X-Device-Key': deviceKey,
        'X-Device-Secret': deviceSecret,
      },
      body: JSON.stringify({ events }),
    }),
  getEvents: (limit = 15, offset = 0) =>
    requestJson<EventHistoryResponse>(`/api/v1/events?limit=${limit}&offset=${offset}`),
  getQueueMetrics: () => requestJson<QueueMetricsResponse>('/api/v1/operations/queue'),
  sendHeartbeat: (deviceKey: string, deviceSecret: string) =>
    requestJson<{ device_key: string; status: string; last_seen_at: string; reconnected: boolean }>(
      `/api/v1/devices/${encodeURIComponent(deviceKey)}/heartbeat`,
      {
        method: 'POST',
        headers: {
          'X-Device-Key': deviceKey,
          'X-Device-Secret': deviceSecret,
        },
      },
    ),
  simulateOffline: (deviceKey: string) =>
    requestJson<{ transitioned_offline: string[] }>(
      `/api/v1/operations/simulate-offline/${encodeURIComponent(deviceKey)}`,
      { method: 'POST' },
    ),
  getRules: () => requestJson<RuleItem[]>('/api/v1/rules'),
  createRule: (payload: RuleCreatePayload) =>
    requestJson<RuleItem>('/api/v1/rules', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateRule: (ruleId: string, payload: Partial<RuleCreatePayload> & { enabled?: boolean }) =>
    requestJson<RuleItem>(`/api/v1/rules/${ruleId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  disableRule: (ruleId: string) =>
    requestJson<RuleItem>(`/api/v1/rules/${ruleId}`, { method: 'DELETE' }),
  getIncidents: (params?: { status?: string; severity?: string }) => {
    const query = new URLSearchParams()
    if (params?.status) query.set('status', params.status)
    if (params?.severity) query.set('severity', params.severity)
    const qs = query.toString()
    return requestJson<IncidentListResponse>(`/api/v1/incidents${qs ? `?${qs}` : ''}`)
  },
  getIncidentDetail: (incidentId: string) =>
    requestJson<IncidentDetail>(`/api/v1/incidents/${incidentId}`),
  acknowledgeIncident: (incidentId: string) =>
    requestJson<IncidentItem>(`/api/v1/incidents/${incidentId}/acknowledge`, { method: 'POST' }),
  resolveIncident: (incidentId: string, resolution_note?: string) =>
    requestJson<IncidentItem>(`/api/v1/incidents/${incidentId}/resolve`, {
      method: 'POST',
      body: JSON.stringify({ resolution_note }),
    }),
  getDashboardSnapshot: (scope: 'role' | 'all' = 'role') =>
    requestJson<DashboardSnapshotResponse>(`/api/v1/dashboard/snapshot?scope=${scope}`),
  getAutoMode: () => requestJson<AutoModeStatus>('/api/v1/operations/auto-mode'),
  setAutoMode: (enabled: boolean, device_keys: string[] = [], interval_seconds = 8) =>
    requestJson<AutoModeStatus>('/api/v1/operations/auto-mode', {
      method: 'POST',
      body: JSON.stringify({ enabled, device_keys, interval_seconds }),
    }),
  bringAllOnline: () =>
    requestJson<{ status: string; updated_at: string }>('/api/v1/operations/bring-all-online', {
      method: 'POST',
    }),
}
