export interface LocationItem {
  id: string
  name: string
  kind: 'warehouse' | 'vehicle' | 'other' | string
  description: string | null
}

export interface DeviceItem {
  id: string
  device_key: string
  name: string
  category: string
  location_id: string
  location_name: string
  location_kind: string
  status: string
  last_seen_at: string | null
  expected_interval_seconds: number
  created_at: string
  updated_at: string
}

export interface DeviceListResponse {
  items: DeviceItem[]
  total: number
}

export interface DeviceEventSummary {
  id: string
  event_id: string
  event_type: string
  event_timestamp: string
  received_at: string
  sequence_number: number | null
  payload: Record<string, unknown>
}

export interface DeviceDetail extends DeviceItem {
  recent_events: DeviceEventSummary[]
}

export interface OperatorItem {
  id: string
  login_identity: string
  display_name: string
  email: string
  enabled: boolean
  roles: string[]
}

export interface DeviceCreatePayload {
  device_key: string
  name: string
  category: string
  location_id: string
  expected_interval_seconds: number
}

export interface DeviceUpdatePayload {
  name?: string
  category?: string
  location_id?: string
  expected_interval_seconds?: number
}

export interface DeviceProvisionResponse {
  device: DeviceItem
  device_secret: string
}

export interface EventIngestPayload {
  event_id: string
  device_id?: string
  event_type: string
  event_timestamp: string
  sequence_number?: number
  payload: Record<string, unknown>
}

export interface EventIngestOutcome {
  event_id: string
  device_key: string
  event_type: string
  status: 'accepted' | 'duplicate'
  received_at: string
  stream_id: string | null
}

export interface BatchIngestResponse {
  total: number
  accepted_count: number
  duplicate_count: number
  rejected_count: number
  outcomes: Array<{
    index: number
    event_id: string | null
    status: string
    stream_id: string | null
    error_code: string | null
    error_detail: string | null
  }>
}

export interface EventHistoryItem {
  id: string
  event_id: string
  device_id: string
  device_key: string
  event_type: string
  event_timestamp: string
  received_at: string
  sequence_number: number | null
  payload: Record<string, unknown>
}

export interface EventHistoryResponse {
  items: EventHistoryItem[]
  total: number
  limit: number
  offset: number
}

export interface QueueMetricsResponse {
  stream_key: string
  consumer_group: string
  stream_length: number
  pending_count: number
  dlq_length: number
  recent_dlq: Array<Record<string, unknown>>
}

export interface RuleItem {
  id: string
  name: string
  description: string | null
  event_type: string
  scope: Record<string, unknown>
  condition: Record<string, unknown>
  actions: Array<Record<string, unknown>>
  severity: 'warning' | 'major' | 'critical' | string
  enabled: boolean
  is_system: boolean
  version: number
  device_category: string | null
  created_by: string | null
  updated_at: string
}

export interface RuleCreatePayload {
  name: string
  description?: string
  event_type: string
  condition: Record<string, unknown>
  severity: 'warning' | 'major' | 'critical'
  device_category?: string | null
}

export interface IncidentItem {
  id: string
  device_id: string
  device_key: string | null
  location_name: string | null
  rule_id: string | null
  rule_version: number | null
  title: string
  severity: string
  status: 'open' | 'acknowledged' | 'resolved' | string
  assignee_operator_id: string | null
  assignee_team: string | null
  triggered_at: string
  updated_at: string
  acknowledged_at: string | null
  resolved_at: string | null
  resolution_note: string | null
  occurrence_count: number
  details: Record<string, unknown>
}

export interface IncidentListResponse {
  items: IncidentItem[]
  total: number
}

export interface IncidentDetail extends IncidentItem {
  evidence_events: Array<{
    id: string
    event_id: string
    event_type: string
    event_timestamp: string
    received_at: string
    payload: Record<string, unknown>
  }>
  audit_logs: Array<{
    id: string
    actor_type: string
    actor_id: string | null
    action: string
    occurred_at: string
    details: Record<string, unknown>
  }>
}

export interface NotificationItem {
  id: string
  incident_id: string | null
  action: string
  recipient: string
  channel: string
  status: string
  attempts: number
  last_error: string | null
  sent_at: string | null
  created_at: string
}

export interface DashboardSnapshotResponse {
  snapshot_at: string
  role_context?: {
    login_identity: string
    display_name: string
    roles: string[]
    primary_role: string
    is_global_scope: boolean
    filtered_team: string | null
    scope_description: string
    permissions: string[]
  }
  summary: {
    online_devices: number
    offline_devices: number
    open_incidents: number
    acknowledged_incidents: number
    critical_active_incidents: number
    enabled_rules: number
    total_events: number
  }
  queue: QueueMetricsResponse
  recent_incidents: IncidentItem[]
  recent_events: Array<{
    id: string
    event_id: string
    device_key: string
    location_name: string
    event_type: string
    event_timestamp: string
    received_at: string
    sequence_number: number | null
    payload: Record<string, unknown>
  }>
  recent_notifications: NotificationItem[]
}

export interface AutoModeStatus {
  enabled: boolean
  interval_seconds: number
  device_keys: string[]
  cycles_run: number
  last_run_at: string | null
}

export interface HealthReadyResponse {
  status: string
  service: string
  timestamp: string
  dependencies: {
    postgres: { status: string; error?: string }
    redis: { status: string; error?: string }
  }
}
