import { useEffect, useRef, useState } from 'react'

export async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init)
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`)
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
    const es = new EventSource(`/api/events?replay=${replay}`)
    es.onopen = () => setConnected(true)
    es.onerror = () => setConnected(false)
    es.onmessage = (m) => cb.current(JSON.parse(m.data))
    return () => es.close()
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
