import { useEffect, useRef, useState } from 'react'
import { token } from './auth'

export class ApiError extends Error { status: number; constructor(status: number, msg: string) { super(msg); this.status = status } }

export async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  const tk = token()
  if (tk) headers.set('Authorization', `Bearer ${tk}`)
  const r = await fetch(path, { ...init, headers })
  if (r.status === 401 && !path.startsWith('/api/auth/')) {
    localStorage.removeItem('munshi.session'); location.href = '/login'
  }
  if (!r.ok) {
    let msg = await r.text()
    try { msg = JSON.parse(msg).detail ?? msg } catch { /* plain text */ }
    throw new ApiError(r.status, msg)
  }
  return r.json()
}

export async function uploadPhoto(file: Blob, kind: 'challan' | 'truck' = 'challan'): Promise<string> {
  const fd = new FormData()
  fd.append('file', file, kind === 'truck' ? 'truck.jpg' : 'challan.jpg')
  fd.append('kind', kind)
  const r = await api<{ photo_id: string }>('/api/photos', { method: 'POST', body: fd })
  return r.photo_id
}

export type BusEvent = { id: number; ts: number; kind: string; [k: string]: any }

/** Subscribe to the server action log (SSE). Calls onEvent for every event, including the replayed history. */
export function useEvents(onEvent: (e: BusEvent) => void, replay = 300) {
  const cb = useRef(onEvent)
  cb.current = onEvent
  const [connected, setConnected] = useState(false)
  useEffect(() => {
    // tickets are single-use, so reconnect by hand with a fresh one (EventSource would retry the old URL)
    let es: EventSource | null = null
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | undefined
    let first = true
    const open = async () => {
      try {
        const { ticket } = await api<{ ticket: string }>('/api/ws-ticket', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ purpose: 'events' }) })
        if (stopped) return
        es = new EventSource(`/api/events?replay=${first ? replay : 0}&ticket=${encodeURIComponent(ticket)}`)
        first = false
        es.onopen = () => setConnected(true)
        es.onmessage = (m) => cb.current(JSON.parse(m.data))
        es.onerror = () => { setConnected(false); es?.close(); if (!stopped) timer = setTimeout(open, 3000) }
      } catch {
        if (!stopped) timer = setTimeout(open, 5000)
      }
    }
    open()
    return () => { stopped = true; clearTimeout(timer); es?.close() }
  }, [replay])
  return connected
}

export function fmtMs(ms?: number | null) {
  if (ms == null) return '—'
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`
}
export function latencyTone(ms?: number | null) {
  if (ms == null) return 'bg-line text-muted'
  return ms < 1000 ? 'bg-ok text-white' : ms <= 1500 ? 'bg-warn text-white' : 'bg-bad text-white'
}
