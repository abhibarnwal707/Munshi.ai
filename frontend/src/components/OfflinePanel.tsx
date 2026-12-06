// Offline mode (NEXT_PHASE 3.1): record each entry (voice + optional challan photo + GPS) into IndexedDB.
// On reconnect the queue uploads; the server makes drafts that still need a spoken or tapped "haan".
import { useEffect, useRef, useState } from 'react'
import { CameraOverlay } from './Camera'
import { Button, Icon, Pill } from './ui'
import { EntryRecorder, listEntries, newId, putEntry, deleteEntry, type OfflineEntry } from '../lib/offline'

const STATUS: Record<string, [string, 'neutral' | 'warning' | 'positive' | 'negative']> = {
  queued: ['Waiting for network', 'neutral'], uploading: ['Uploading…', 'neutral'], uploaded: ['Uploaded · confirm with Munshi', 'warning'],
  needs_confirm: ['Needs your yes', 'warning'], posted: ['Posted', 'positive'], failed: ['Upload failed · will retry', 'negative'],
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
    <div className="cut-br overflow-hidden bg-surface">
      <div className="hazard-ink h-1.5 opacity-80" aria-hidden="true" />
      <div className="space-y-3 p-4">
        <div>
          <div className="spec">Offline mode</div>
          <p className="mt-1 text-[17px] font-semibold leading-snug">Entries are saved on this phone.</p>
          <p className="mt-1 text-[15px] text-ink-2">Bolo: vendor, maal, quantity, challan number. Network aane par Munshi sab bhej dega, aur aap confirm karenge.</p>
        </div>
        <div className="flex items-center gap-4">
          <button onClick={toggle} className={`press grid h-20 w-20 shrink-0 place-items-center rounded-full text-white ${recording ? 'bg-signal mic-live' : 'bg-ink'}`} aria-label={recording ? 'Stop recording' : 'Record one entry'}>
            <Icon name={recording ? 'stop' : 'mic'} size={32} stroke={2} />
          </button>
          <div className="min-w-0 flex-1 text-[15px]">
            {recording ? <b className="tabular font-semibold">Recording… {secs} s · tap to stop</b> : audio ? <b className="font-semibold">Voice recorded ({Math.round(audio.blob.size / 1024)} KB)</b> : <span className="text-ink-2">Tap to record one entry</span>}
            <div className="mt-2 flex flex-wrap gap-2">
              <Button size="md" icon="camera" onClick={() => setCamera(true)}>{photo ? 'Retake photo' : 'Challan photo'}</Button>
              <Button variant="primary" size="md" icon="check" disabled={!audio || recording} onClick={save}>Save entry</Button>
            </div>
          </div>
        </div>
        {err && <div className="text-sm text-negative">{err}</div>}
        {items.length > 0 && (
          <ul className="border-t border-rule">
            {items.map((e) => (
              <li key={e.id} className="flex items-center gap-2 border-b border-rule py-2.5 text-sm">
                <span className="tabular w-12 text-muted">{new Date(e.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
                <span className="flex min-w-0 flex-1 items-center gap-1.5 text-ink-2"><Icon name="mic" size={15} />{e.photo && <Icon name="camera" size={15} />}</span>
                <Pill tone={STATUS[e.status]?.[1] ?? 'neutral'}>{STATUS[e.status]?.[0] ?? e.status}</Pill>
                {['uploaded', 'posted'].includes(e.status) && <button className="press grid h-8 w-8 place-items-center rounded-[3px] text-muted hover:bg-raised" aria-label="Remove from list" onClick={async () => { await deleteEntry(e.id); refresh() }}><Icon name="x" size={16} /></button>}
              </li>
            ))}
          </ul>
        )}
      </div>
      {camera && <CameraOverlay kind="challan" auto={false} onCapture={(b) => { setPhoto(b); setCamera(false) }} onClose={() => setCamera(false)} />}
    </div>
  )
}
