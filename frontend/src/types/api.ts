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

export interface HealthReadyResponse {
  status: string
  service: string
  timestamp: string
  dependencies: {
    postgres: { status: string; error?: string }
    redis: { status: string; error?: string }
  }
}
