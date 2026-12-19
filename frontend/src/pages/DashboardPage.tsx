import { Link } from 'react-router-dom'

export function DashboardPage() {
  return (
    <section className="card stack">
      <h1>Live Operations Dashboard</h1>
      <p className="muted">
        Live incident queue, rule management, and WebSocket event feed will be wired in upcoming steps.
      </p>
      <div>
        <Link to="/devices" className="link">
          View seeded 32-device fleet &rarr;
        </Link>
      </div>
    </section>
  )
}
