import { Link, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient } from '../services/apiClient'

export function IncidentDetailPage() {
  const { incidentId = '' } = useParams<{ incidentId: string }>()
  const qc = useQueryClient()

  const detailQuery = useQuery({
    queryKey: ['incident', incidentId],
    queryFn: () => apiClient.getIncidentDetail(incidentId),
    enabled: Boolean(incidentId),
  })

  const ackMutation = useMutation({
    mutationFn: () => apiClient.acknowledgeIncident(incidentId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['incident', incidentId] }),
  })

  const resolveMutation = useMutation({
    mutationFn: () => apiClient.resolveIncident(incidentId, 'Resolved from incident detail'),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['incident', incidentId] }),
  })

  if (detailQuery.isLoading) return <p className="muted">Loading incident...</p>
  if (detailQuery.isError || !detailQuery.data) {
    return (
      <div className="card stack">
        <p className="err">Incident not found.</p>
        <Link to="/dashboard" className="link">&larr; Back to Dashboard</Link>
      </div>
    )
  }

  const inc = detailQuery.data

  return (
    <div className="stack">
      <div>
        <Link to="/dashboard" className="link">&larr; Back to Dashboard</Link>
      </div>

      <section className="card stack">
        <div className="page-header">
          <div>
            <h1>{inc.title}</h1>
            <p className="muted">
              Device: <span className="mono">{inc.device_key ?? inc.device_id}</span> | Location: {inc.location_name ?? '-'}
            </p>
          </div>
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            {inc.status === 'open' && (
              <button type="button" className="btn" onClick={() => ackMutation.mutate()}>
                Acknowledge
              </button>
            )}
            {inc.status !== 'resolved' && (
              <button type="button" className="btn btn-primary" onClick={() => resolveMutation.mutate()}>
                Resolve
              </button>
            )}
          </div>
        </div>

        <dl className="detail-grid">
          <div><dt>Status</dt><dd>{inc.status}</dd></div>
          <div><dt>Severity</dt><dd>{inc.severity}</dd></div>
          <div><dt>Assigned Team</dt><dd>{inc.assignee_team ?? '-'}</dd></div>
          <div><dt>Occurrences</dt><dd>{inc.occurrence_count}</dd></div>
          <div><dt>Rule Version</dt><dd>{inc.rule_version ?? '-'}</dd></div>
          <div><dt>Triggered At</dt><dd className="mono">{new Date(inc.triggered_at).toLocaleString()}</dd></div>
        </dl>
      </section>

      <section className="card stack">
        <h2>Evidence Events ({inc.evidence_events.length})</h2>
        <table className="data-table">
          <thead>
            <tr><th>Event Type</th><th>Event Time</th><th>Received At</th><th>Payload</th></tr>
          </thead>
          <tbody>
            {inc.evidence_events.map((ev) => (
              <tr key={ev.id}>
                <td className="mono">{ev.event_type}</td>
                <td className="mono">{new Date(ev.event_timestamp).toLocaleString()}</td>
                <td className="mono">{new Date(ev.received_at).toLocaleString()}</td>
                <td className="mono">{JSON.stringify(ev.payload)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card stack">
        <h2>Audit Trail ({inc.audit_logs.length})</h2>
        <table className="data-table">
          <thead>
            <tr><th>Time</th><th>Actor</th><th>Action</th><th>Details</th></tr>
          </thead>
          <tbody>
            {inc.audit_logs.map((a) => (
              <tr key={a.id}>
                <td className="mono">{new Date(a.occurred_at).toLocaleString()}</td>
                <td>{a.actor_id ?? a.actor_type}</td>
                <td className="mono">{a.action}</td>
                <td className="mono">{JSON.stringify(a.details)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  )
}
