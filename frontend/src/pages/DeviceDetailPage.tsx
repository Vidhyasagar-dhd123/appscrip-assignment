import { Link, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../services/apiClient'

export function DeviceDetailPage() {
  const { deviceId = '' } = useParams<{ deviceId: string }>()

  const detailQuery = useQuery({
    queryKey: ['device', deviceId],
    queryFn: () => apiClient.getDeviceDetail(deviceId),
    enabled: Boolean(deviceId),
  })

  if (detailQuery.isLoading) {
    return <p className="muted">Loading device details...</p>
  }

  if (detailQuery.isError || !detailQuery.data) {
    return (
      <div className="card stack">
        <p className="err">
          {detailQuery.error instanceof Error ? detailQuery.error.message : 'Device not found'}
        </p>
        <Link to="/devices" className="link">
          &larr; Back to Device Inventory
        </Link>
      </div>
    )
  }

  const device = detailQuery.data

  return (
    <div className="stack">
      <div>
        <Link to="/devices" className="link">
          &larr; Back to Device Inventory
        </Link>
      </div>

      <section className="card stack">
        <div className="page-header">
          <div>
            <h1 className="mono">{device.device_key}</h1>
            <p className="muted">{device.name}</p>
          </div>
          <span className={`badge ${device.status === 'online' ? 'badge-ok' : 'badge-err'}`}>
            {device.status}
          </span>
        </div>

        <dl className="detail-grid">
          <div>
            <dt>UUID</dt>
            <dd className="mono">{device.id}</dd>
          </div>
          <div>
            <dt>Category</dt>
            <dd>{device.category}</dd>
          </div>
          <div>
            <dt>Location</dt>
            <dd>
              {device.location_name} ({device.location_kind})
            </dd>
          </div>
          <div>
            <dt>Expected Interval</dt>
            <dd>{device.expected_interval_seconds}s</dd>
          </div>
          <div>
            <dt>Last Seen</dt>
            <dd className="mono">
              {device.last_seen_at ? new Date(device.last_seen_at).toLocaleString() : 'Never'}
            </dd>
          </div>
        </dl>
      </section>

      <section className="card stack">
        <h2>Recent Events</h2>
        {device.recent_events.length === 0 ? (
          <p className="muted">No events persisted for this device yet.</p>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Event Type</th>
                  <th>Event Timestamp</th>
                  <th>Received At</th>
                  <th>Seq</th>
                  <th>Payload</th>
                </tr>
              </thead>
              <tbody>
                {device.recent_events.map((ev) => (
                  <tr key={ev.id}>
                    <td className="mono">{ev.event_type}</td>
                    <td className="mono">{new Date(ev.event_timestamp).toLocaleString()}</td>
                    <td className="mono">{new Date(ev.received_at).toLocaleString()}</td>
                    <td>{ev.sequence_number ?? '—'}</td>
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
