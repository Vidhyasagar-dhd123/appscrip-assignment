import { FormEvent, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient } from '../services/apiClient'
import type { EventIngestOutcome, EventIngestPayload } from '../types/api'

const SAMPLE_PAYLOADS: Record<string, string> = {
  temperature_reading: JSON.stringify({ temperature: 4.5, unit: 'celsius' }, null, 2),
  humidity_reading: JSON.stringify({ humidity: 55.0 }, null, 2),
  cargo_door_opened: JSON.stringify({ door_id: 'BAY-1', is_open: true }, null, 2),
  cargo_door_closed: JSON.stringify({ door_id: 'BAY-1', is_open: false }, null, 2),
  compressor_failure: JSON.stringify({ reason: 'Pressure drop', code: 'COMP-ERR-01' }, null, 2),
  power_failure: JSON.stringify({ reason: 'Grid outage', code: 'PWR-001' }, null, 2),
  device_battery_critical: JSON.stringify({ battery_percent: 12.0 }, null, 2),
  vehicle_location_updated: JSON.stringify({ latitude: 12.9716, longitude: 77.5946, speed_kmh: 62 }, null, 2),
  vehicle_route_deviation: JSON.stringify({ latitude: 12.98, longitude: 77.61, deviation_meters: 850 }, null, 2),
  device_heartbeat: JSON.stringify({ uptime_seconds: 3600 }, null, 2),
  unknown_event_type: JSON.stringify({ invalid: true }, null, 2),
}

export function SimulatorPage() {
  const qc = useQueryClient()
  const devicesQuery = useQuery({
    queryKey: ['devices', 'simulator'],
    queryFn: () => apiClient.getDevices(),
  })

  const queueQuery = useQuery({
    queryKey: ['operations', 'queue'],
    queryFn: apiClient.getQueueMetrics,
    refetchInterval: 4_000,
  })

  const eventsQuery = useQuery({
    queryKey: ['events', 'persisted'],
    queryFn: () => apiClient.getEvents(15, 0),
    refetchInterval: 4_000,
  })

  const autoModeQuery = useQuery({
    queryKey: ['operations', 'auto-mode'],
    queryFn: apiClient.getAutoMode,
    refetchInterval: 4_000,
  })

  const autoModeMutation = useMutation({
    mutationFn: (enabled: boolean) => apiClient.setAutoMode(enabled, autoSelectedKeys, 8),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['operations', 'auto-mode'] })
      qc.invalidateQueries({ queryKey: ['devices'] })
      setHistory((prev) => [
        {
          time: new Date().toLocaleTimeString(),
          ok: true,
          detail: `AUTO-MODE | enabled=${res.enabled} | devices=${res.device_keys.join(', ') || '-'} | interval=${res.interval_seconds}s`,
        },
        ...prev.slice(0, 19),
      ])
    },
  })

  const toggleAutoDevice = (key: string) => {
    setAutoSelectedKeys((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key],
    )
  }

  const [deviceKey, setDeviceKey] = useState('TEMP-101')
  const [deviceSecret, setDeviceSecret] = useState('fw-dev-secret-TEMP-101')
  const [eventType, setEventType] = useState('temperature_reading')
  const [eventId, setEventId] = useState<string>(() => crypto.randomUUID())
  const [lastSentEventId, setLastSentEventId] = useState<string | null>(null)
  const [sequenceNumber, setSequenceNumber] = useState(1)
  const [payloadText, setPayloadText] = useState(SAMPLE_PAYLOADS.temperature_reading)
  const [formError, setFormError] = useState<string | null>(null)
  const [autoSelectedKeys, setAutoSelectedKeys] = useState<string[]>(['TEMP-101', 'HUM-201', 'GPS-401'])
  const [history, setHistory] = useState<Array<{ time: string; ok: boolean; detail: string }>>([])

  const sendMutation = useMutation({
    mutationFn: async (override?: {
      eventId?: string
      eventType?: string
      payload?: Record<string, unknown>
    }): Promise<EventIngestOutcome> => {
      const targetId = override?.eventId ?? eventId
      const targetType = override?.eventType ?? eventType
      const parsedPayload =
        override?.payload ?? (JSON.parse(payloadText) as Record<string, unknown>)
      return apiClient.ingestEvent(deviceKey, deviceSecret, {
        event_id: targetId,
        device_id: deviceKey,
        event_type: targetType,
        event_timestamp: new Date().toISOString(),
        sequence_number: Number(sequenceNumber),
        payload: parsedPayload,
      })
    },
    onSuccess: (res) => {
      setFormError(null)
      setLastSentEventId(res.event_id)
      setEventId(crypto.randomUUID())
      setSequenceNumber((n) => n + 1)
      setHistory((prev) => [
        {
          time: new Date().toLocaleTimeString(),
          ok: true,
          detail: `${res.status.toUpperCase()} | ${res.device_key} | ${res.event_type} | stream=${res.stream_id ?? '-'} | id=${res.event_id}`,
        },
        ...prev.slice(0, 19),
      ])
      qc.invalidateQueries({ queryKey: ['operations', 'queue'] })
      qc.invalidateQueries({ queryKey: ['events', 'persisted'] })
    },
    onError: (err) => {
      const msg = err instanceof Error ? err.message : 'Request failed'
      setFormError(msg)
      setHistory((prev) => [
        {
          time: new Date().toLocaleTimeString(),
          ok: false,
          detail: msg,
        },
        ...prev.slice(0, 19),
      ])
    },
  })

  const batchMutation = useMutation({
    mutationFn: (events: EventIngestPayload[]) => apiClient.ingestBatch(deviceKey, deviceSecret, events),
    onSuccess: (res) => {
      setFormError(null)
      setHistory((prev) => [
        {
          time: new Date().toLocaleTimeString(),
          ok: true,
          detail: `BATCH total=${res.total} | accepted=${res.accepted_count} | duplicate=${res.duplicate_count} | rejected=${res.rejected_count}`,
        },
        ...prev.slice(0, 19),
      ])
      qc.invalidateQueries({ queryKey: ['operations', 'queue'] })
      qc.invalidateQueries({ queryKey: ['events', 'persisted'] })
    },
    onError: (err) => {
      const msg = err instanceof Error ? err.message : 'Batch request failed'
      setFormError(msg)
      setHistory((prev) => [
        {
          time: new Date().toLocaleTimeString(),
          ok: false,
          detail: msg,
        },
        ...prev.slice(0, 19),
      ])
    },
  })

  const heartbeatMutation = useMutation({
    mutationFn: () => apiClient.sendHeartbeat(deviceKey, deviceSecret),
    onSuccess: (res) => {
      setFormError(null)
      setHistory((prev) => [
        {
          time: new Date().toLocaleTimeString(),
          ok: true,
          detail: `HEARTBEAT | ${res.device_key} | status=${res.status} | reconnected=${res.reconnected}`,
        },
        ...prev.slice(0, 19),
      ])
      qc.invalidateQueries({ queryKey: ['devices'] })
    },
    onError: (err) => {
      const msg = err instanceof Error ? err.message : 'Heartbeat failed'
      setFormError(msg)
      setHistory((prev) => [
        {
          time: new Date().toLocaleTimeString(),
          ok: false,
          detail: msg,
        },
        ...prev.slice(0, 19),
      ])
    },
  })

  const offlineMutation = useMutation({
    mutationFn: () => apiClient.simulateOffline(deviceKey),
    onSuccess: (res) => {
      setFormError(null)
      setHistory((prev) => [
        {
          time: new Date().toLocaleTimeString(),
          ok: true,
          detail: `SIMULATE OFFLINE | transitioned=${res.transitioned_offline.join(', ') || 'none (already offline)'}`,
        },
        ...prev.slice(0, 19),
      ])
      qc.invalidateQueries({ queryKey: ['devices'] })
    },
  })

  const sendBuffered500 = () => {
    const baseMs = Date.now() - 30 * 60 * 1000
    const batch: EventIngestPayload[] = Array.from({ length: 500 }, (_, i) => ({
      event_id: crypto.randomUUID(),
      device_id: deviceKey,
      event_type: 'temperature_reading',
      event_timestamp: new Date(baseMs + i * 1000).toISOString(),
      sequence_number: i + 1,
      payload: { temperature: Number((3.0 + (i % 5) * 0.2).toFixed(1)), unit: 'celsius' },
    }))
    batchMutation.mutate(batch)
  }

  const sendOutOfOrderBatch = () => {
    const now = Date.now()
    const timestamps = [now - 60_000, now - 300_000, now - 120_000]
    const seqs = [30, 10, 20]
    const batch: EventIngestPayload[] = timestamps.map((ts, i) => ({
      event_id: crypto.randomUUID(),
      device_id: deviceKey,
      event_type: 'temperature_reading',
      event_timestamp: new Date(ts).toISOString(),
      sequence_number: seqs[i],
      payload: { temperature: 4.0 + i * 0.3, unit: 'celsius' },
    }))
    batchMutation.mutate(batch)
  }

  const handleDeviceChange = (key: string) => {
    setDeviceKey(key)
    setDeviceSecret(`fw-dev-secret-${key}`)
  }

  const handleEventTypeChange = (type: string) => {
    setEventType(type)
    setPayloadText(SAMPLE_PAYLOADS[type] ?? '{}')
  }

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    try {
      JSON.parse(payloadText)
    } catch {
      setFormError('Payload must be valid JSON before sending.')
      return
    }
    setFormError(null)
    sendMutation.mutate({})
  }

  return (
    <div className="stack">
      <section className="page-header">
        <div>
          <h1>Device Simulator (Simulation Only)</h1>
          <p className="muted">
            Use the one-click scenarios below or customize a device event to test ingestion, worker processing, and failure recovery.
          </p>
        </div>
        <div className="stat-row" aria-live="polite">
          <div className="stat-chip">
            <span className="stat-label">Stream Len</span>
            <strong>{queueQuery.data?.stream_length ?? '-'}</strong>
          </div>
          <div className="stat-chip">
            <span className="stat-label">Pending</span>
            <strong>{queueQuery.data?.pending_count ?? '-'}</strong>
          </div>
          <div className="stat-chip">
            <span className="stat-label">DLQ</span>
            <strong>{queueQuery.data?.dlq_length ?? '-'}</strong>
          </div>
        </div>
      </section>

      <section className="card stack" aria-label="One-click simulation scenarios">
        <h2>Quick Scenarios ({deviceKey})</h2>
        <div className="preset-row">
          <button
            type="button"
            className="btn btn-primary"
            disabled={sendMutation.isPending}
            onClick={() =>
              sendMutation.mutate({
                eventId: crypto.randomUUID(),
                eventType: 'temperature_reading',
                payload: { temperature: 4.2, unit: 'celsius' },
              })
            }
          >
            Send Normal Temp (4.2°C)
          </button>
          <button
            type="button"
            className="btn"
            disabled={sendMutation.isPending}
            onClick={() =>
              sendMutation.mutate({
                eventId: crypto.randomUUID(),
                eventType: 'temperature_reading',
                payload: { temperature: 11.5, unit: 'celsius' },
              })
            }
          >
            Send High Temp Breach (11.5°C)
          </button>
          <button
            type="button"
            className="btn"
            disabled={sendMutation.isPending || !lastSentEventId}
            onClick={() => {
              if (!lastSentEventId) return
              sendMutation.mutate({
                eventId: lastSentEventId,
                eventType: 'temperature_reading',
                payload: { temperature: 4.2, unit: 'celsius' },
              })
            }}
          >
            Duplicate Last Event
          </button>
          <button
            type="button"
            className="btn"
            disabled={sendMutation.isPending}
            onClick={() =>
              sendMutation.mutate({
                eventId: crypto.randomUUID(),
                eventType: 'unknown_event_type',
                payload: { invalid: true },
              })
            }
          >
            Send Malformed Event
          </button>
          <button
            type="button"
            className="btn"
            disabled={batchMutation.isPending}
            onClick={sendOutOfOrderBatch}
          >
            Send Out-of-Order (3)
          </button>
          <button
            type="button"
            className="btn"
            disabled={batchMutation.isPending}
            onClick={sendBuffered500}
          >
            {batchMutation.isPending ? 'Sending Batch...' : 'Send 500 Buffered Events'}
          </button>
          <button
            type="button"
            className="btn"
            disabled={offlineMutation.isPending}
            onClick={() => offlineMutation.mutate()}
          >
            Simulate Offline Timeout
          </button>
          <button
            type="button"
            className="btn"
            disabled={heartbeatMutation.isPending}
            onClick={() => heartbeatMutation.mutate()}
          >
            Send Heartbeat / Reconnect
          </button>
          <button
            type="button"
            className={`btn ${autoModeQuery.data?.enabled ? 'btn-primary' : ''}`}
            disabled={autoModeMutation.isPending || (!autoModeQuery.data?.enabled && autoSelectedKeys.length === 0)}
            onClick={() => autoModeMutation.mutate(!autoModeQuery.data?.enabled)}
          >
            {autoModeQuery.data?.enabled
              ? `Stop Auto-Mode (${autoModeQuery.data.device_keys.length} active, cycles: ${autoModeQuery.data.cycles_run})`
              : `Start Auto-Mode (${autoSelectedKeys.length} selected)`}
          </button>
        </div>

        <fieldset style={{ border: '1px solid #cbd5e1', borderRadius: '6px', padding: '0.75rem' }}>
          <legend style={{ fontSize: '0.85rem', fontWeight: 600, padding: '0 0.35rem' }}>
            Select Devices for Persistent Auto-Mode ({autoSelectedKeys.length} selected)
          </legend>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem 1rem' }}>
            {(devicesQuery.data?.items ?? []).map((d) => (
              <label key={d.id} style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem', fontSize: '0.82rem' }}>
                <input
                  type="checkbox"
                  checked={autoSelectedKeys.includes(d.device_key)}
                  onChange={() => toggleAutoDevice(d.device_key)}
                  disabled={autoModeQuery.data?.enabled}
                />
                <span className="mono">{d.device_key}</span>
              </label>
            ))}
          </div>
        </fieldset>
      </section>

      <form className="card stack" onSubmit={handleSubmit}>
        <h2>Custom Event Builder</h2>
        <div className="filter-bar">
          <div className="field-group">
            <label htmlFor="sim-device">Device</label>
            <select id="sim-device" value={deviceKey} onChange={(e) => handleDeviceChange(e.target.value)}>
              {(devicesQuery.data?.items ?? []).map((d) => (
                <option key={d.id} value={d.device_key}>
                  {d.device_key} — {d.name}
                </option>
              ))}
              {(devicesQuery.data?.items ?? []).length === 0 && (
                <option value="TEMP-101">TEMP-101</option>
              )}
            </select>
          </div>

          <div className="field-group">
            <label htmlFor="sim-secret">Device Secret (X-Device-Secret)</label>
            <input
              id="sim-secret"
              type="text"
              value={deviceSecret}
              onChange={(e) => setDeviceSecret(e.target.value)}
              required
            />
          </div>

          <div className="field-group">
            <label htmlFor="sim-type">Event Type</label>
            <select id="sim-type" value={eventType} onChange={(e) => handleEventTypeChange(e.target.value)}>
              {Object.keys(SAMPLE_PAYLOADS).map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>

          <div className="field-group">
            <label htmlFor="sim-seq">Sequence Number</label>
            <input
              id="sim-seq"
              type="number"
              min={0}
              value={sequenceNumber}
              onChange={(e) => setSequenceNumber(Number(e.target.value))}
            />
          </div>
        </div>

        <div className="filter-bar">
          <div className="field-group">
            <label htmlFor="sim-event-id">Event ID (UUID)</label>
            <input
              id="sim-event-id"
              type="text"
              value={eventId}
              onChange={(e) => setEventId(e.target.value)}
              className="mono"
              required
            />
          </div>
          <div style={{ display: 'flex', alignItems: 'flex-end', gap: '0.5rem', flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setEventId(crypto.randomUUID())
                setSequenceNumber((n) => n + 1)
              }}
            >
              New Event ID
            </button>
            <button type="submit" className="btn btn-primary" disabled={sendMutation.isPending}>
              {sendMutation.isPending ? 'Sending...' : 'Send Custom Event'}
            </button>
          </div>
        </div>

        <div className="field-group">
          <label htmlFor="sim-payload">Payload (JSON)</label>
          <textarea
            id="sim-payload"
            rows={4}
            value={payloadText}
            onChange={(e) => setPayloadText(e.target.value)}
            className="mono"
          />
        </div>

        {formError && (
          <p className="err" role="alert">
            {formError}
          </p>
        )}
      </form>

      <section className="card stack" aria-live="polite">
        <h2>HTTP Acceptance Log</h2>
        {history.length === 0 ? (
          <p className="muted">No events submitted in this session yet.</p>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">Time</th>
                  <th scope="col">Outcome</th>
                  <th scope="col">Details</th>
                </tr>
              </thead>
              <tbody>
                {history.map((item, idx) => (
                  <tr key={idx}>
                    <td className="mono">{item.time}</td>
                    <td>
                      <span className={`badge ${item.ok ? 'badge-ok' : 'badge-err'}`}>
                        {item.ok ? '202' : 'ERROR'}
                      </span>
                    </td>
                    <td className="mono">{item.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card stack">
        <h2>Persisted Events in PostgreSQL (Latest 15 of {eventsQuery.data?.total ?? 0})</h2>
        {eventsQuery.isLoading ? (
          <p className="muted">Loading persisted events...</p>
        ) : (eventsQuery.data?.items.length ?? 0) === 0 ? (
          <p className="muted">No events persisted yet. Ensure event-worker is running to drain the stream.</p>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">Device</th>
                  <th scope="col">Event Type</th>
                  <th scope="col">Seq</th>
                  <th scope="col">Event Time</th>
                  <th scope="col">Received At</th>
                  <th scope="col">Payload</th>
                </tr>
              </thead>
              <tbody>
                {eventsQuery.data!.items.map((ev) => (
                  <tr key={ev.id}>
                    <td className="mono">{ev.device_key}</td>
                    <td className="mono">{ev.event_type}</td>
                    <td>{ev.sequence_number ?? '-'}</td>
                    <td className="mono">{new Date(ev.event_timestamp).toLocaleString()}</td>
                    <td className="mono">{new Date(ev.received_at).toLocaleString()}</td>
                    <td className="mono">{JSON.stringify(ev.payload)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}
