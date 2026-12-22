import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { getActiveOperatorLogin } from '../services/apiClient'

export type SocketStatus = 'connecting' | 'connected' | 'reconnecting' | 'disconnected'

export interface LiveUpdateMessage {
  type: string
  occurred_at: string
  data: Record<string, unknown>
}

const WS_BASE_URL =
  import.meta.env.VITE_WS_URL ||
  (import.meta.env.VITE_API_HOST
    ? `wss://${import.meta.env.VITE_API_HOST}/ws/operations`
    : 'ws://localhost:8000/ws/operations')

export function useOperationsSocket() {
  const qc = useQueryClient()
  const [status, setStatus] = useState<SocketStatus>('connecting')
  const [lastUpdatedAt, setLastUpdatedAt] = useState<string | null>(null)
  const [liveMessages, setLiveMessages] = useState<LiveUpdateMessage[]>([])

  const retryCountRef = useRef(0)
  const wasDisconnectedRef = useRef(false)

  useEffect(() => {
    let active = true
    let ws: WebSocket | null = null
    let timerId: number | null = null

    const connect = () => {
      if (!active) return
      const operator = encodeURIComponent(getActiveOperatorLogin())
      setStatus(retryCountRef.current > 0 ? 'reconnecting' : 'connecting')

      ws = new WebSocket(`${WS_BASE_URL}?operator=${operator}`)

      ws.onopen = () => {
        if (!active) return
        setStatus('connected')
        setLastUpdatedAt(new Date().toISOString())
        if (wasDisconnectedRef.current) {
          // Reconcile state via authoritative REST snapshot after reconnect
          qc.invalidateQueries({ queryKey: ['dashboard', 'snapshot'] })
          qc.invalidateQueries({ queryKey: ['incidents'] })
          qc.invalidateQueries({ queryKey: ['devices'] })
        }
        retryCountRef.current = 0
        wasDisconnectedRef.current = false
      }

      ws.onmessage = (event) => {
        if (!active) return
        try {
          const parsed = JSON.parse(String(event.data)) as LiveUpdateMessage
          if (!parsed.type || !parsed.data) return
          setLastUpdatedAt(parsed.occurred_at || new Date().toISOString())
          setLiveMessages((prev) => [parsed, ...prev.slice(0, 24)])
          qc.invalidateQueries({ queryKey: ['dashboard', 'snapshot'] })
          qc.invalidateQueries({ queryKey: ['incidents'] })
        } catch {
          // Ignore malformed non-JSON messages
        }
      }

      ws.onclose = () => {
        if (!active) return
        wasDisconnectedRef.current = true
        setStatus('reconnecting')
        const attempt = retryCountRef.current
        retryCountRef.current += 1
        const baseDelay = Math.min(30_000, 1000 * 2 ** attempt)
        const jitter = Math.floor(Math.random() * 500)
        timerId = window.setTimeout(connect, baseDelay + jitter)
      }

      ws.onerror = () => {
        ws?.close()
      }
    }

    connect()

    return () => {
      active = false
      if (timerId !== null) window.clearTimeout(timerId)
      if (ws) {
        ws.onclose = null
        ws.close()
      }
      setStatus('disconnected')
    }
  }, [qc])

  return { status, lastUpdatedAt, liveMessages }
}
