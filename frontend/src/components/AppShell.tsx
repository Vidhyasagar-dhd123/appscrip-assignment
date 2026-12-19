import { NavLink, Outlet } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../services/apiClient'

export function AppShell() {
  const healthQuery = useQuery({
    queryKey: ['health', 'ready'],
    queryFn: apiClient.getReadyHealth,
    refetchInterval: 30_000,
  })

  const isHealthy = healthQuery.data?.status === 'ok'

  return (
    <div className="app-layout">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-mark">FW</span>
            <div>
              <div className="brand-title">FrostWatch</div>
              <div className="brand-sub">Cold-Chain Operations</div>
            </div>
          </div>

          <nav className="nav-links" aria-label="Primary">
            <NavLink to="/dashboard" className={({ isActive }) => (isActive ? 'nav-link active' : 'nav-link')}>
              Dashboard
            </NavLink>
            <NavLink to="/devices" className={({ isActive }) => (isActive ? 'nav-link active' : 'nav-link')}>
              Devices
            </NavLink>
            <NavLink to="/simulator" className={({ isActive }) => (isActive ? 'nav-link active' : 'nav-link')}>
              Simulator
            </NavLink>
          </nav>

          <div className="health-pill" title="API & dependency readiness">
            <span className={`dot ${healthQuery.isLoading ? 'dot-pending' : isHealthy ? 'dot-ok' : 'dot-err'}`} />
            <span>
              {healthQuery.isLoading
                ? 'Checking API...'
                : isHealthy
                  ? 'API & Deps Ready'
                  : 'API Degraded / Unreachable'}
            </span>
          </div>
        </div>
      </header>

      <main className="page-container">
        <Outlet />
      </main>
    </div>
  )
}
