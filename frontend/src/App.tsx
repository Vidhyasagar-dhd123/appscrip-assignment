import { useEffect, useState } from 'react'

interface HealthResponse {
  status: string
  service: string
  timestamp: string
}

export function App() {
  const [apiHealth, setApiHealth] = useState<HealthResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  const apiBaseUrl = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'

  useEffect(() => {
    fetch(`${apiBaseUrl}/health/live`)
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        return res.json() as Promise<HealthResponse>
      })
      .then((data) => setApiHealth(data))
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : 'Unable to reach API')
      })
  }, [apiBaseUrl])

  return (
    <main className="shell">
      <header className="header">
        <h1>FrostWatch</h1>
        <p>Cold-Chain Operations Platform — Initial Scaffold</p>
      </header>
      <section className="card">
        <h2>API Liveness</h2>
        {apiHealth ? (
          <p className="ok">
            Connected to <strong>{apiHealth.service}</strong> ({apiHealth.status}) at{' '}
            {apiHealth.timestamp}
          </p>
        ) : error ? (
          <p className="err">API unreachable: {error}</p>
        ) : (
          <p>Checking API...</p>
        )}
      </section>
    </main>
  )
}

export default App
