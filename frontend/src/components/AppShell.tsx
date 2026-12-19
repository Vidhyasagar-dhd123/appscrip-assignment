import { useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  apiClient,
  getActiveOperatorLogin,
  setActiveOperatorLogin,
} from '../services/apiClient'

export function AppShell() {
  const qc = useQueryClient()
  const [operatorLogin, setOperatorLogin] = useState<string>(() => getActiveOperatorLogin())

  const healthQuery = useQuery({
    queryKey: ['health', 'ready'],
    queryFn: apiClient.getReadyHealth,
    refetchInterval: 30_000,
  })

  const operatorsQuery = useQuery({
    queryKey: ['operators'],
    queryFn: apiClient.getOperators,
  })

  const activeOperator = (operatorsQuery.data ?? []).find(
    (op) => op.login_identity === operatorLogin,
  )

  const handleOperatorChange = (login: string) => {
    setActiveOperatorLogin(login)
    setOperatorLogin(login)
    qc.invalidateQueries()
  }

  const isHealthy = healthQuery.data?.status === 'ok'

  return (
    <div className="app-layout">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>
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

          <div className="topbar-right">
            <div className="operator-switcher">
              <label htmlFor="operator-select" className="sr-only">
                Active Operator
              </label>
              <select
                id="operator-select"
                value={operatorLogin}
                onChange={(e) => handleOperatorChange(e.target.value)}
                title={activeOperator ? `Roles: ${activeOperator.roles.join(', ')}` : 'Demo operator'}
              >
                {(operatorsQuery.data ?? []).map((op) => (
                  <option key={op.id} value={op.login_identity}>
                    {op.display_name} ({op.roles.join(', ')})
                  </option>
                ))}
                {(operatorsQuery.data ?? []).length === 0 && (
                  <option value={operatorLogin}>{operatorLogin}</option>
                )}
              </select>
            </div>

            <div className="health-pill" title="API & dependency readiness" aria-live="polite">
              <span
                className={`dot ${healthQuery.isLoading ? 'dot-pending' : isHealthy ? 'dot-ok' : 'dot-err'}`}
                aria-hidden="true"
              />
              <span>
                {healthQuery.isLoading
                  ? 'Checking API...'
                  : isHealthy
                    ? 'API & Deps Ready'
                    : 'API Degraded'}
              </span>
            </div>
          </div>
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className="page-container">
        <Outlet />
      </main>
    </div>
  )
}
