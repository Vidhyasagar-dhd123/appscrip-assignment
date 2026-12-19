import { FormEvent, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient, getActiveOperatorLogin } from '../services/apiClient'
import type { DeviceItem, DeviceProvisionResponse } from '../types/api'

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
  const qc = useQueryClient()
  const [locationId, setLocationId] = useState('')
  const [category, setCategory] = useState('')
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')

  const [showCreateForm, setShowCreateForm] = useState(false)
  const [newKey, setNewKey] = useState('')
  const [newName, setNewName] = useState('')
  const [newCategory, setNewCategory] = useState('temperature_sensor')
  const [newLocationId, setNewLocationId] = useState('')
  const [newInterval, setNewInterval] = useState(60)
  const [provisionedSecret, setProvisionedSecret] = useState<DeviceProvisionResponse | null>(null)

  const [editingDevice, setEditingDevice] = useState<DeviceItem | null>(null)
  const [editName, setEditName] = useState('')
  const [editLocationId, setEditLocationId] = useState('')
  const [editInterval, setEditInterval] = useState(60)

  const operatorsQuery = useQuery({
    queryKey: ['operators'],
    queryFn: apiClient.getOperators,
  })
  const activeOperator = (operatorsQuery.data ?? []).find(
    (op) => op.login_identity === getActiveOperatorLogin(),
  )
  const isAdmin = activeOperator?.roles.includes('system_administrator') ?? false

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

  const createMutation = useMutation({
    mutationFn: apiClient.createDevice,
    onSuccess: (res) => {
      setProvisionedSecret(res)
      setShowCreateForm(false)
      setNewKey('')
      setNewName('')
      qc.invalidateQueries({ queryKey: ['devices'] })
    },
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: { name: string; location_id: string; expected_interval_seconds: number } }) =>
      apiClient.updateDevice(id, payload),
    onSuccess: () => {
      setEditingDevice(null)
      qc.invalidateQueries({ queryKey: ['devices'] })
    },
  })

  const bringOnlineMutation = useMutation({
    mutationFn: apiClient.bringAllOnline,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['devices'] })
      qc.invalidateQueries({ queryKey: ['dashboard', 'snapshot'] })
    },
  })

  const summary = useMemo(() => {
    const items = devicesQuery.data?.items ?? []
    const online = items.filter((d) => d.status === 'online').length
    const offline = items.filter((d) => d.status === 'offline').length
    return { total: items.length, online, offline }
  }, [devicesQuery.data])

  const handleCreateSubmit = (e: FormEvent) => {
    e.preventDefault()
    const targetLocationId = newLocationId || locationsQuery.data?.[0]?.id || ''
    if (!targetLocationId) return
    createMutation.mutate({
      device_key: newKey.trim(),
      name: newName.trim(),
      category: newCategory,
      location_id: targetLocationId,
      expected_interval_seconds: Number(newInterval),
    })
  }

  const startEdit = (device: DeviceItem) => {
    setEditingDevice(device)
    setEditName(device.name)
    setEditLocationId(device.location_id)
    setEditInterval(device.expected_interval_seconds)
  }

  const handleEditSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (!editingDevice) return
    updateMutation.mutate({
      id: editingDevice.id,
      payload: {
        name: editName.trim(),
        location_id: editLocationId,
        expected_interval_seconds: Number(editInterval),
      },
    })
  }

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
          <button
            type="button"
            className="btn"
            disabled={bringOnlineMutation.isPending}
            onClick={() => bringOnlineMutation.mutate()}
          >
            {bringOnlineMutation.isPending ? 'Restoring...' : 'Bring All Online (Sim)'}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!isAdmin}
            title={isAdmin ? 'Register a new device' : 'Requires System Administrator role'}
            onClick={() => {
              setProvisionedSecret(null)
              setShowCreateForm((prev) => !prev)
            }}
          >
            {showCreateForm ? 'Cancel' : '+ Register Device'}
          </button>
        </div>
      </section>

      {!isAdmin && (
        <p className="muted">
          Device registration and configuration edits require the <strong>system_administrator</strong> role (switch operator in the top bar).
        </p>
      )}

      {provisionedSecret && (
        <section className="card banner-ok stack">
          <div className="page-header">
            <strong>Device Provisioned: {provisionedSecret.device.device_key}</strong>
            <button type="button" className="btn" onClick={() => setProvisionedSecret(null)}>
              Dismiss
            </button>
          </div>
          <p className="muted">
            Copy this credential secret now — it is shown once and never stored in plaintext:
          </p>
          <code className="secret-box">{provisionedSecret.device_secret}</code>
        </section>
      )}

      {showCreateForm && (
        <form className="card stack" onSubmit={handleCreateSubmit}>
          <h2>Register New Device</h2>
          <div className="filter-bar">
            <input
              required
              placeholder="Device Key (e.g. TEMP-111)"
              value={newKey}
              onChange={(e) => setNewKey(e.target.value)}
            />
            <input
              required
              placeholder="Device Name"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
            />
            <select value={newCategory} onChange={(e) => setNewCategory(e.target.value)}>
              {Object.entries(CATEGORY_LABELS).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
            <select
              value={newLocationId || locationsQuery.data?.[0]?.id || ''}
              onChange={(e) => setNewLocationId(e.target.value)}
            >
              {(locationsQuery.data ?? []).map((loc) => (
                <option key={loc.id} value={loc.id}>
                  {loc.name} ({loc.kind})
                </option>
              ))}
            </select>
            <input
              type="number"
              min={5}
              max={86400}
              value={newInterval}
              onChange={(e) => setNewInterval(Number(e.target.value))}
              placeholder="Interval (sec)"
            />
          </div>
          {createMutation.isError && (
            <p className="err">
              {createMutation.error instanceof Error ? createMutation.error.message : 'Failed to register device'}
            </p>
          )}
          <div>
            <button type="submit" className="btn btn-primary" disabled={createMutation.isPending}>
              {createMutation.isPending ? 'Provisioning...' : 'Provision Device'}
            </button>
          </div>
        </form>
      )}

      {editingDevice && (
        <form className="card stack" onSubmit={handleEditSubmit}>
          <div className="page-header">
            <h2>Edit Device: {editingDevice.device_key}</h2>
            <button type="button" className="btn" onClick={() => setEditingDevice(null)}>
              Cancel
            </button>
          </div>
          <div className="filter-bar">
            <input
              required
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              placeholder="Device Name"
            />
            <select value={editLocationId} onChange={(e) => setEditLocationId(e.target.value)}>
              {(locationsQuery.data ?? []).map((loc) => (
                <option key={loc.id} value={loc.id}>
                  {loc.name} ({loc.kind})
                </option>
              ))}
            </select>
            <input
              type="number"
              min={5}
              max={86400}
              value={editInterval}
              onChange={(e) => setEditInterval(Number(e.target.value))}
            />
          </div>
          {updateMutation.isError && (
            <p className="err">
              {updateMutation.error instanceof Error ? updateMutation.error.message : 'Failed to update device'}
            </p>
          )}
          <div>
            <button type="submit" className="btn btn-primary" disabled={updateMutation.isPending}>
              {updateMutation.isPending ? 'Saving...' : 'Save Changes'}
            </button>
          </div>
        </form>
      )}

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
                  {isAdmin && <th>Actions</th>}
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
                    {isAdmin && (
                      <td>
                        <button type="button" className="btn btn-sm" onClick={() => startEdit(device)}>
                          Edit
                        </button>
                      </td>
                    )}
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
