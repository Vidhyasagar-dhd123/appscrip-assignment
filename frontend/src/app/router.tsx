import { Navigate, createBrowserRouter } from 'react-router-dom'
import { AppShell } from '../components/AppShell'
import { DashboardPage } from '../pages/DashboardPage'
import { DeviceDetailPage } from '../pages/DeviceDetailPage'
import { DevicesPage } from '../pages/DevicesPage'
import { IncidentDetailPage } from '../pages/IncidentDetailPage'
import { SimulatorPage } from '../pages/SimulatorPage'

export const router = createBrowserRouter([
  {
    path: '/',
    element: <AppShell />,
    children: [
      { index: true, element: <Navigate to="/devices" replace /> },
      { path: 'dashboard', element: <DashboardPage /> },
      { path: 'incidents/:incidentId', element: <IncidentDetailPage /> },
      { path: 'devices', element: <DevicesPage /> },
      { path: 'devices/:deviceId', element: <DeviceDetailPage /> },
      { path: 'simulator', element: <SimulatorPage /> },
    ],
  },
])
