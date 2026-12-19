import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../services/apiClient'

const CATEGORY_LABELS: Record<string, string> = {
  temperature_sensor: 'Temperature Sensor',
  humidity_sensor: 'Humidity Sensor',
  door_sensor: 'Door Sensor',
  gps_tracker: 'GPS Tracker',
  refrigeration_controller: 'Refrigeration Controller',
  power_monitor: 'Power Monitor',
  gateway: 'IoT Gateway',
}

export function DevicesPage() {
  const [locationId, setLocationId] = useState('')
  const [category, setCategory] = useState('')
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')

  const locationsQuery = useQuery({
    queryKey: ['locations'],
    queryFn: apiClient.getLocations,
  })

  const devicesQuery = useQuery({
    queryKey: ['devices', { locationId, category, status, search }],
    queryFn: () =>
      apiClient.getDevices({
        location_id: locationId || undefined,
        category: category || undefined,
        status: status || undefined,
        search: search || undefined,
      }),
  })

  const summary = useMemo(() => {
    const items = devicesQuery.data?.items ?? []
    const online = items.filter((d) => d.status === 'online').length
    const offline = items.filter((d) => d.status === 'offline').length
    return { total: items.length, online, offline }
  }, [devicesQuery.data])

  return (
    <div className="stack">
      <section className="page-header">
        <div>
          <h1>Device Fleet Inventory</h1>
          <p className="muted">
            Showing seeded &amp; registered devices across 2 warehouses and 3 refrigerated trucks.
            Note: device <strong>status</strong> reflects current connectivity state, separate from historical offline incidents.
          </p>
        </div>
        <div className="stat-row">
          <div className="stat-chip">
            <span className="stat-label">Visible</span>
            <strong>{summary.total}</strong>
          </div>
          <div className="stat-chip">
            <span className="stat-label">Online</span>
            <strong className="ok">{summary.online}</strong>
          </div>
          <div className="stat-chip">
            <span className="stat-label">Offline</span>
            <strong className="err">{summary.offline}</strong>
          </div>
        </div>
      </section>

      <section className="card filter-bar">
        <input
          type="search"
          placeholder="Search device ID or name..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="Search devices"
        />

        <select value={locationId} onChange={(e) => setLocationId(e.target.value)} aria-label="Filter by location">
          <option value="">All Locations</option>
          {(locationsQuery.data ?? []).map((loc) => (
            <option key={loc.id} value={loc.id}>
              {loc.name} ({loc.kind})
            </option>
          ))}
        </select>

        <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Filter by category">
          <option value="">All Categories</option>
          {Object.entries(CATEGORY_LABELS).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>

        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by status">
          <option value="">All Statuses</option>
          <option value="online">Online</option>
          <option value="offline">Offline</option>
        </select>
      </section>

      <section className="card">
        {devicesQuery.isLoading ? (
          <p className="muted">Loading devices...</p>
        ) : devicesQuery.isError ? (
          <p className="err">
            Failed to load devices: {devicesQuery.error instanceof Error ? devicesQuery.error.message : 'Unknown error'}
          </p>
        ) : (devicesQuery.data?.items.length ?? 0) === 0 ? (
          <p className="muted">No devices match the selected filters.</p>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Device Key</th>
                  <th>Name</th>
                  <th>Category</th>
                  <th>Location</th>
                  <th>Status</th>
                  <th>Interval</th>
                  <th>Last Seen</th>
                </tr>
              </thead>
              <tbody>
                {devicesQuery.data!.items.map((device) => (
                  <tr key={device.id}>
                    <td>
                      <Link to={`/devices/${device.device_key}`} className="mono link">
                        {device.device_key}
                      </Link>
                    </td>
                    <td>{device.name}</td>
                    <td>{CATEGORY_LABELS[device.category] ?? device.category}</td>
                    <td>
                      {device.location_name}{' '}
                      <span className="badge badge-neutral">{device.location_kind}</span>
                    </td>
                    <td>
                      <span className={`badge ${device.status === 'online' ? 'badge-ok' : 'badge-err'}`}>
                        {device.status}
                      </span>
                    </td>
                    <td>{device.expected_interval_seconds}s</td>
                    <td className="mono">
                      {device.last_seen_at ? new Date(device.last_seen_at).toLocaleString() : 'Never'}
                    </td>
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
