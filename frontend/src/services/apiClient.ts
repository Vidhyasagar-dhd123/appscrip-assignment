import type {
  DeviceDetail,
  DeviceListResponse,
  HealthReadyResponse,
  LocationItem,
} from '../types/api'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
    ...init,
  })

  if (!response.ok) {
    let message = `Request failed with HTTP ${response.status}`
    try {
      const errBody = (await response.json()) as { detail?: string }
      if (errBody.detail) message = errBody.detail
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(message)
  }

  return response.json() as Promise<T>
}

export const apiClient = {
  getReadyHealth: () => requestJson<HealthReadyResponse>('/health/ready'),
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
}
