import { FormEvent, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useOperationsSocket } from '../hooks/useOperationsSocket'
import { apiClient, getActiveOperatorLogin } from '../services/apiClient'

export function DashboardPage() {
  const qc = useQueryClient()
  const [tab, setTab] = useState<'incidents' | 'events' | 'notifications' | 'rules'>('incidents')
  const [statusFilter, setStatusFilter] = useState('')
  const [scopeMode, setScopeMode] = useState<'role' | 'all'>('role')
  const [actionError, setActionError] = useState<string | null>(null)

  // Rule builder form state
  const [showRuleForm, setShowRuleForm] = useState(false)
  const [ruleName, setRuleName] = useState('')
  const [eventType, setEventType] = useState('temperature_reading')
  const [field, setField] = useState('temperature')
  const [operator, setOperator] = useState('gt')
  const [value, setValue] = useState('8')
  const [severity, setSeverity] = useState<'warning' | 'major' | 'critical'>('major')

  const { status: wsStatus, lastUpdatedAt, liveMessages } = useOperationsSocket()

  const snapshotQuery = useQuery({
    queryKey: ['dashboard', 'snapshot', scopeMode],
    queryFn: () => apiClient.getDashboardSnapshot(scopeMode),
  })

  const operatorsQuery = useQuery({
    queryKey: ['operators'],
    queryFn: apiClient.getOperators,
  })
  const activeOp = (operatorsQuery.data ?? []).find(
    (o) => o.login_identity === getActiveOperatorLogin(),
  )
  const canManageRules =
    activeOp?.roles.some((r) => r === 'operations_manager' || r === 'system_administrator') ?? false

  const rulesQuery = useQuery({
    queryKey: ['rules'],
    queryFn: apiClient.getRules,
  })

  const ackMutation = useMutation({
    mutationFn: apiClient.acknowledgeIncident,
    onSuccess: () => {
      setActionError(null)
      qc.invalidateQueries({ queryKey: ['incidents'] })
      qc.invalidateQueries({ queryKey: ['dashboard', 'snapshot'] })
    },
    onError: (err) => setActionError(err instanceof Error ? err.message : 'Acknowledge failed'),
  })

  const resolveMutation = useMutation({
    mutationFn: (id: string) => apiClient.resolveIncident(id, 'Resolved by operator'),
    onSuccess: () => {
      setActionError(null)
      qc.invalidateQueries({ queryKey: ['incidents'] })
      qc.invalidateQueries({ queryKey: ['dashboard', 'snapshot'] })
    },
    onError: (err) => setActionError(err instanceof Error ? err.message : 'Resolve failed'),
  })

  const createRuleMutation = useMutation({
    mutationFn: apiClient.createRule,
    onSuccess: () => {
      setShowRuleForm(false)
      setRuleName('')
      qc.invalidateQueries({ queryKey: ['rules'] })
      qc.invalidateQueries({ queryKey: ['dashboard', 'snapshot'] })
    },
  })

  const toggleRuleMutation = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) =>
      apiClient.updateRule(id, { enabled }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['rules'] })
      qc.invalidateQueries({ queryKey: ['dashboard', 'snapshot'] })
    },
  })

  const handleCreateRule = (e: FormEvent) => {
    e.preventDefault()
    createRuleMutation.mutate({
      name: ruleName.trim(),
      event_type: eventType,
      severity,
      condition: {
        type: 'threshold',
        field: field.trim(),
        operator,
        value: Number(value),
      },
    })
  }

  const summary = snapshotQuery.data?.summary
  const roleCtx = snapshotQuery.data?.role_context
  const isStale = wsStatus !== 'connected'
  const effectiveUpdated = lastUpdatedAt ?? snapshotQuery.data?.snapshot_at ?? null
  const visibleIncidents = (snapshotQuery.data?.recent_incidents ?? []).filter((inc) =>
    statusFilter ? inc.status === statusFilter : true,
  )

  return (
    <div className="stack">
      <section className="page-header">
        <div>
          <h1>Operations Dashboard</h1>
          <p className="muted">
            WebSocket: <strong>{wsStatus}</strong>
            {effectiveUpdated ? ` | Last updated: ${new Date(effectiveUpdated).toLocaleTimeString()}` : ''}
            {isStale ? ' (Live stream disconnected — showing last known snapshot)' : ''}
          </p>
        </div>
        <div className="stat-row">
          <div className="stat-chip">
            <span className="stat-label">Online</span>
            <strong className="ok">{summary?.online_devices ?? '-'}</strong>
          </div>
          <div className="stat-chip">
            <span className="stat-label">Offline</span>
            <strong className="err">{summary?.offline_devices ?? '-'}</strong>
          </div>
          <div className="stat-chip">
            <span className="stat-label">Open Incidents</span>
            <strong className="err">{summary?.open_incidents ?? '-'}</strong>
          </div>
          <div className="stat-chip">
            <span className="stat-label">Active Rules</span>
            <strong>{summary?.enabled_rules ?? '-'}</strong>
          </div>
          <button
            type="button"
            className="btn"
            onClick={() => qc.invalidateQueries({ queryKey: ['dashboard', 'snapshot'] })}
          >
            Refresh
          </button>
        </div>
      </section>

      {roleCtx && (
        <section className="card stack" aria-label="Active operator role context">
          <div className="page-header">
            <div>
              <strong>
                Role View: {roleCtx.display_name} ({roleCtx.primary_role})
              </strong>
              <p className="muted">
                Scope: {roleCtx.scope_description}
                {roleCtx.filtered_team ? ` — Showing incidents & notifications routed to ${roleCtx.filtered_team}` : ' — Showing all teams'}
              </p>
            </div>
            <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
              <label htmlFor="scope-select" className="muted">Queue Scope:</label>
              <select
                id="scope-select"
                value={scopeMode}
                onChange={(e) => setScopeMode(e.target.value as 'role' | 'all')}
              >
                <option value="role">My Role</option>
                <option value="all">All Teams</option>
              </select>
            </div>
          </div>
          <p className="muted">
            Permitted actions: {roleCtx.permissions.join(' | ')}
          </p>
        </section>
      )}

      {actionError && (
        <p className="err" role="alert">
          {actionError}
        </p>
      )}

      <div role="tablist" aria-label="Dashboard sections" style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'incidents'}
          className={`btn ${tab === 'incidents' ? 'btn-primary' : ''}`}
          onClick={() => setTab('incidents')}
        >
          Incidents ({visibleIncidents.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'events'}
          className={`btn ${tab === 'events' ? 'btn-primary' : ''}`}
          onClick={() => setTab('events')}
        >
          Events &amp; Live Feed
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'notifications'}
          className={`btn ${tab === 'notifications' ? 'btn-primary' : ''}`}
          onClick={() => setTab('notifications')}
        >
          Notifications ({snapshotQuery.data?.recent_notifications.length ?? 0})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'rules'}
          className={`btn ${tab === 'rules' ? 'btn-primary' : ''}`}
          onClick={() => setTab('rules')}
        >
          Rules ({rulesQuery.data?.length ?? 0})
        </button>
      </div>

      {tab === 'incidents' && (
        <section className="card stack">
          <div className="page-header">
            <h2>Incident Queue</h2>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              aria-label="Filter incidents by status"
            >
              <option value="">All Statuses</option>
              <option value="open">Open</option>
              <option value="acknowledged">Acknowledged</option>
              <option value="resolved">Resolved</option>
            </select>
          </div>

          {snapshotQuery.isLoading ? (
            <p className="muted">Loading incidents...</p>
          ) : visibleIncidents.length === 0 ? (
            <p className="muted">No incidents for this role/filter.</p>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col">Severity</th>
                    <th scope="col">Status</th>
                    <th scope="col">Title</th>
                    <th scope="col">Device</th>
                    <th scope="col">Assigned Team</th>
                    <th scope="col">Count</th>
                    <th scope="col">Updated</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleIncidents.map((inc) => (
                    <tr key={inc.id}>
                      <td>
                        <span className={`badge ${inc.severity === 'critical' ? 'badge-err' : 'badge-neutral'}`}>
                          {inc.severity}
                        </span>
                      </td>
                      <td>{inc.status}</td>
                      <td>
                        <Link to={`/incidents/${inc.id}`} className="link">
                          {inc.title}
                        </Link>
                      </td>
                      <td className="mono">{inc.device_key ?? inc.device_id}</td>
                      <td>{inc.assignee_team ?? '-'}</td>
                      <td>{inc.occurrence_count}</td>
                      <td className="mono">{new Date(inc.updated_at).toLocaleString()}</td>
                      <td style={{ display: 'flex', gap: '0.35rem' }}>
                        {inc.status === 'open' && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={ackMutation.isPending}
                            onClick={() => ackMutation.mutate(inc.id)}
                          >
                            Ack
                          </button>
                        )}
                        {inc.status !== 'resolved' && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={resolveMutation.isPending}
                            onClick={() => resolveMutation.mutate(inc.id)}
                          >
                            Resolve
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {tab === 'events' && (
        <div className="stack">
          <section className="card stack">
            <h2>Live WebSocket Activity ({liveMessages.length})</h2>
            {liveMessages.length === 0 ? (
              <p className="muted">Waiting for live updates from WebSocket...</p>
            ) : (
              <table className="data-table">
                <thead>
                  <tr><th>Time</th><th>Type</th><th>Data</th></tr>
                </thead>
                <tbody>
                  {liveMessages.map((m, idx) => (
                    <tr key={idx}>
                      <td className="mono">{new Date(m.occurred_at).toLocaleTimeString()}</td>
                      <td className="mono">{m.type}</td>
                      <td className="mono">{JSON.stringify(m.data)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section className="card stack">
            <h2>Recent Persisted Events (Snapshot)</h2>
            <table className="data-table">
              <thead>
                <tr><th>Device</th><th>Type</th><th>Event Time</th><th>Received At</th><th>Payload</th></tr>
              </thead>
              <tbody>
                {(snapshotQuery.data?.recent_events ?? []).map((ev) => (
                  <tr key={ev.id}>
                    <td className="mono">{ev.device_key}</td>
                    <td className="mono">{ev.event_type}</td>
                    <td className="mono">{new Date(ev.event_timestamp).toLocaleString()}</td>
                    <td className="mono">{new Date(ev.received_at).toLocaleString()}</td>
                    <td className="mono">{JSON.stringify(ev.payload)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </div>
      )}

      {tab === 'notifications' && (
        <section className="card stack">
          <h2>Notification Delivery &amp; Retry Status</h2>
          {(snapshotQuery.data?.recent_notifications.length ?? 0) === 0 ? (
            <p className="muted">No notifications queued yet.</p>
          ) : (
            <table className="data-table">
              <thead>
                <tr><th>Action</th><th>Recipient</th><th>Status</th><th>Attempts</th><th>Last Error</th><th>Created</th></tr>
              </thead>
              <tbody>
                {snapshotQuery.data!.recent_notifications.map((n) => (
                  <tr key={n.id}>
                    <td className="mono">{n.action}</td>
                    <td>{n.recipient}</td>
                    <td>
                      <span className={`badge ${n.status === 'sent' ? 'badge-ok' : n.status === 'failed' ? 'badge-err' : 'badge-neutral'}`}>
                        {n.status}
                      </span>
                    </td>
                    <td>{n.attempts}</td>
                    <td className="mono">{n.last_error ?? '-'}</td>
                    <td className="mono">{new Date(n.created_at).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}

      {tab === 'rules' && (
        <section className="card stack">
          <div className="page-header">
            <h2>Configured Rules</h2>
            <button
              type="button"
              className="btn btn-primary"
              disabled={!canManageRules}
              title={canManageRules ? 'Create custom rule' : 'Requires operations_manager or system_administrator'}
              onClick={() => setShowRuleForm((prev) => !prev)}
            >
              {showRuleForm ? 'Cancel' : '+ Create Rule'}
            </button>
          </div>

          {showRuleForm && (
            <form className="card stack" onSubmit={handleCreateRule}>
              <h3>Create Threshold Rule</h3>
              <div className="filter-bar">
                <input
                  required
                  placeholder="Rule Name"
                  value={ruleName}
                  onChange={(e) => setRuleName(e.target.value)}
                />
                <select value={eventType} onChange={(e) => setEventType(e.target.value)}>
                  <option value="temperature_reading">temperature_reading</option>
                  <option value="humidity_reading">humidity_reading</option>
                  <option value="device_battery_critical">device_battery_critical</option>
                </select>
                <input
                  required
                  placeholder="Field (e.g. temperature)"
                  value={field}
                  onChange={(e) => setField(e.target.value)}
                />
                <select value={operator} onChange={(e) => setOperator(e.target.value)}>
                  <option value="gt">&gt; (gt)</option>
                  <option value="lt">&lt; (lt)</option>
                  <option value="gte">&gt;= (gte)</option>
                  <option value="lte">&lt;= (lte)</option>
                  <option value="eq">= (eq)</option>
                </select>
                <input
                  required
                  type="number"
                  step="any"
                  value={value}
                  onChange={(e) => setValue(e.target.value)}
                />
                <select
                  value={severity}
                  onChange={(e) => setSeverity(e.target.value as 'warning' | 'major' | 'critical')}
                >
                  <option value="warning">warning</option>
                  <option value="major">major</option>
                  <option value="critical">critical</option>
                </select>
              </div>
              {createRuleMutation.isError && (
                <p className="err">
                  {createRuleMutation.error instanceof Error
                    ? createRuleMutation.error.message
                    : 'Failed to create rule'}
                </p>
              )}
              <div>
                <button type="submit" className="btn btn-primary" disabled={createRuleMutation.isPending}>
                  {createRuleMutation.isPending ? 'Saving...' : 'Save Rule'}
                </button>
              </div>
            </form>
          )}

          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Event Type</th>
                  <th>Severity</th>
                  <th>Kind</th>
                  <th>Ver</th>
                  <th>Enabled</th>
                  <th>Condition</th>
                  {canManageRules && <th>Action</th>}
                </tr>
              </thead>
              <tbody>
                {(rulesQuery.data ?? []).map((rule) => (
                  <tr key={rule.id}>
                    <td>{rule.name}</td>
                    <td className="mono">{rule.event_type}</td>
                    <td>{rule.severity}</td>
                    <td>{rule.is_system ? 'System' : 'Custom'}</td>
                    <td>v{rule.version}</td>
                    <td>{rule.enabled ? 'Yes' : 'No'}</td>
                    <td className="mono">{JSON.stringify(rule.condition)}</td>
                    {canManageRules && (
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() =>
                            toggleRuleMutation.mutate({ id: rule.id, enabled: !rule.enabled })
                          }
                        >
                          {rule.enabled ? 'Disable' : 'Enable'}
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  )
}
