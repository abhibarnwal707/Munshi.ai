// Offline mode (NEXT_PHASE 3.1): record each entry (voice + optional challan photo + GPS) into IndexedDB.
// On reconnect the queue uploads; the server makes drafts that still need a spoken or tapped "haan".
import { useEffect, useRef, useState } from 'react'
import { CameraOverlay } from './Camera'
import { EntryRecorder, listEntries, newId, putEntry, deleteEntry, type OfflineEntry } from '../lib/offline'

const STATUS: Record<string, string> = {
  queued: '⏳ waiting for network', uploading: '⬆ uploading…', uploaded: '✅ uploaded · confirm in Munshi',
  needs_confirm: '✋ needs your confirm', posted: '✔ posted', failed: '⚠ upload failed · will retry',
}

export function OfflinePanel({ site, userId, onChange }: { site: string; userId: number; onChange: () => void }) {
  const rec = useRef<EntryRecorder | null>(null)
  const [recording, setRecording] = useState(false)
  const [secs, setSecs] = useState(0)
  const [audio, setAudio] = useState<{ blob: Blob; type: string } | null>(null)
  const [photo, setPhoto] = useState<Blob | null>(null)
  const [camera, setCamera] = useState(false)
  const [items, setItems] = useState<OfflineEntry[]>([])
  const [err, setErr] = useState<string | null>(null)

  const refresh = async () => { setItems(await listEntries()); onChange() }
  useEffect(() => { refresh() }, []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!recording) return
    const t = setInterval(() => setSecs((s) => s + 1), 1000)
    return () => clearInterval(t)
  }, [recording])

  async function toggle() {
    setErr(null)
    if (!recording) {
      try {
        rec.current = new EntryRecorder(); await rec.current.start(); setSecs(0); setRecording(true)
        navigator.vibrate?.([30])
      } catch (e) { setErr(`Mic: ${(e as Error).message}`) }
      return
    }
    const blob = await rec.current!.stop()
    setRecording(false)
    setAudio({ blob, type: rec.current!.type })
    navigator.vibrate?.([30, 40, 30])
  }

  async function save() {
    if (!audio) return
    const gps = await new Promise<OfflineEntry['gps']>((res) => {
      if (!navigator.geolocation) return res(undefined)
      navigator.geolocation.getCurrentPosition((p) => res({ lat: p.coords.latitude, lng: p.coords.longitude, acc: p.coords.accuracy }),
        () => res(undefined), { timeout: 5000, maximumAge: 120000 })
    })
    await putEntry({ id: newId(), created_at: Date.now(), site, user_id: userId, audio: audio.blob, audio_type: audio.type,
      photo: photo ?? undefined, gps, status: 'queued' })
    setAudio(null); setPhoto(null)
    await refresh()
  }

  return (
    <div className="space-y-3 rounded-2xl border-2 border-warn bg-warn/10 p-4">
      <div className="text-sm font-bold uppercase tracking-wide text-ink">📴 Offline mode · entries are saved on this phone</div>
      <div className="text-[15px] text-ink-2">Bolo: vendor, maal, quantity, challan number. Network aane par Munshi sab bhej dega, aur aap confirm karenge.</div>
      <div className="flex items-center gap-3">
        <button onClick={toggle} className={`grid h-20 w-20 shrink-0 place-items-center rounded-full text-3xl text-white ${recording ? 'bg-bad mic-live' : 'bg-ink'}`} aria-label="record entry">
          {recording ? '■' : '🎙'}
        </button>
        <div className="min-w-0 flex-1 text-sm">
          {recording ? <b>Recording… {secs}s</b> : audio ? <b>✔ Voice recorded ({Math.round(audio.blob.size / 1024)} KB)</b> : 'Tap to record one entry'}
          <div className="mt-1 flex gap-2">
            <button onClick={() => setCamera(true)} className="rounded-lg border border-line bg-card px-3 py-2 font-semibold">📷 {photo ? 'Retake' : 'Challan photo'}</button>
            <button disabled={!audio || recording} onClick={save} className="rounded-lg bg-ink px-3 py-2 font-bold text-white disabled:opacity-40">Save entry</button>
          </div>
        </div>
      </div>
      {err && <div className="text-sm text-bad">{err}</div>}
      {items.length > 0 && (
        <ul className="divide-y divide-line rounded-xl bg-card text-sm">
          {items.map((e) => (
            <li key={e.id} className="flex items-center justify-between gap-2 px-3 py-2">
              <span>{new Date(e.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} · {e.photo ? '🎙+📷' : '🎙'}</span>
              <span className="text-xs font-semibold">{STATUS[e.status] ?? e.status}</span>
              {['uploaded', 'posted'].includes(e.status) && <button className="text-xs text-muted" onClick={async () => { await deleteEntry(e.id); refresh() }}>✕</button>}
            </li>
          ))}
        </ul>
      )}
      {camera && <CameraOverlay kind="challan" auto={false} onCapture={(b) => { setPhoto(b); setCamera(false) }} onClose={() => setCamera(false)} />}
    </div>
  )
}
