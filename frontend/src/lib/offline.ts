// Offline capture queue (NEXT_PHASE 3.1): entries recorded with no network live in IndexedDB until they upload.
// The server turns each one into DRAFTS only; nothing is posted until the supervisor confirms by voice or tap.
import { api } from './api'

export type OfflineStatus = 'queued' | 'uploading' | 'uploaded' | 'needs_confirm' | 'posted' | 'failed'
export type OfflineEntry = {
  id: string // client UUID = idempotency key
  created_at: number
  site: string
  user_id: number
  audio: Blob
  audio_type: string
  photo?: Blob
  gps?: { lat: number; lng: number; acc?: number }
  status: OfflineStatus
  result?: any
  error?: string
}

const DB = 'munshi-offline'
const STORE = 'entries'

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const r = indexedDB.open(DB, 1)
    r.onupgradeneeded = () => r.result.createObjectStore(STORE, { keyPath: 'id' })
    r.onsuccess = () => resolve(r.result)
    r.onerror = () => reject(r.error)
  })
}

async function tx<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open()
  return new Promise((resolve, reject) => {
    const t = db.transaction(STORE, mode)
    const req = fn(t.objectStore(STORE))
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

export const putEntry = (e: OfflineEntry) => tx('readwrite', (s) => s.put(e))
export const listEntries = async () => ((await tx('readonly', (s) => s.getAll())) as OfflineEntry[]).sort((a, b) => a.created_at - b.created_at)
export const deleteEntry = (id: string) => tx('readwrite', (s) => s.delete(id))

/** Upload every queued entry once; safe to call repeatedly (the server dedups on the client id). */
export async function syncAll(onChange?: () => void): Promise<number> {
  let sent = 0
  for (const e of await listEntries()) {
    if (!['queued', 'failed'].includes(e.status)) continue
    await putEntry({ ...e, status: 'uploading' }); onChange?.()
    try {
      const fd = new FormData()
      fd.append('client_id', e.id)
      fd.append('recorded_at', String(Math.round(e.created_at / 1000)))
      fd.append('audio', e.audio, 'entry.wav')
      if (e.photo) fd.append('photo', e.photo, 'challan.jpg')
      if (e.gps) { fd.append('lat', String(e.gps.lat)); fd.append('lng', String(e.gps.lng)) }
      const r = await api('/api/offline/entries', { method: 'POST', body: fd })
      await putEntry({ ...e, status: r.status === 'posted' ? 'posted' : 'uploaded', result: r, error: undefined })
      sent++
    } catch (err) {
      await putEntry({ ...e, status: 'failed', error: (err as Error).message })
    }
    onChange?.()
  }
  return sent
}

/** Record one entry as 16 kHz mono WAV through the same capture worklet as live mode (no codec guesswork:
 * WAV is a format Gemini accepts, and the worklet already band-limits and resamples). ~32 KB per second. */
export class EntryRecorder {
  private ctx: AudioContext | null = null
  private stream: MediaStream | null = null
  private frames: Int16Array[] = []
  type = 'audio/wav'

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } })
    let src: MediaStreamAudioSourceNode
    try { this.ctx = new AudioContext({ sampleRate: 16000 }); src = this.ctx.createMediaStreamSource(this.stream) }
    catch { await this.ctx?.close().catch(() => {}); this.ctx = new AudioContext(); src = this.ctx.createMediaStreamSource(this.stream) }
    await this.ctx.audioWorklet.addModule('/worklets/capture.js')
    const node = new AudioWorkletNode(this.ctx, 'capture')
    this.frames = []
    node.port.onmessage = (e) => this.frames.push(new Int16Array(e.data.pcm as ArrayBuffer))
    src.connect(node)
  }

  async stop(): Promise<Blob> {
    this.stream?.getTracks().forEach((t) => t.stop())
    await this.ctx?.close().catch(() => {})
    return wav(this.frames, 16000)
  }
}

export function wav(frames: Int16Array[], rate: number): Blob {
  const n = frames.reduce((k, f) => k + f.length, 0)
  const buf = new ArrayBuffer(44 + n * 2)
  const v = new DataView(buf)
  const str = (o: number, x: string) => { for (let i = 0; i < x.length; i++) v.setUint8(o + i, x.charCodeAt(i)) }
  str(0, 'RIFF'); v.setUint32(4, 36 + n * 2, true); str(8, 'WAVE'); str(12, 'fmt ')
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true)
  v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); str(36, 'data'); v.setUint32(40, n * 2, true)
  let o = 44
  for (const f of frames) for (let i = 0; i < f.length; i++, o += 2) v.setInt16(o, f[i], true)
  return new Blob([buf], { type: 'audio/wav' })
}

export function newId(): string {
  return crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`
}
