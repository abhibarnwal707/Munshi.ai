// Real-voice pilot (NEXT_PHASE 2.2.4): teammates read the prompts on their own phones. Each clip is captured as
// 16 kHz WAV through the same worklet as the live app and uploaded with consent. Opened via /record?k=<pilot code>.
import { useEffect, useRef, useState } from 'react'
import { EntryRecorder } from '../lib/offline'

type Prompt = { id: string; lang: string; text: string }
const LANG: Record<string, string> = { hi: 'Hindi', hinglish: 'Hinglish', ta: 'Tamil', tanglish: 'Tanglish', en: 'English' }

export default function Record() {
  const k = new URLSearchParams(location.search).get('k') ?? ''
  const [prompts, setPrompts] = useState<Prompt[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [speaker, setSpeaker] = useState(localStorage.getItem('munshi.pilot.speaker') ?? '')
  const [consent, setConsent] = useState(false)
  const [noisy, setNoisy] = useState(false)
  const [lang, setLang] = useState('all')
  const [done, setDone] = useState<Record<string, 'ok' | 'err' | 'up'>>({})
  const [rec, setRec] = useState<string | null>(null)
  const recorder = useRef<EntryRecorder | null>(null)

  useEffect(() => {
    fetch(`/api/pilot/prompts?k=${encodeURIComponent(k)}`).then(async (r) => (r.ok ? setPrompts(await r.json()) : setErr('This recording link is not valid.')))
  }, [k])

  const ready = consent && /^[a-z][a-z0-9]{1,23}$/.test(speaker)

  async function toggle(p: Prompt) {
    if (rec && rec !== p.id) return
    if (!rec) {
      recorder.current = new EntryRecorder()
      try { await recorder.current.start(); setRec(p.id) } catch (e) { setErr(`Mic: ${(e as Error).message}`) }
      return
    }
    const blob = await recorder.current!.stop()
    setRec(null)
    setDone((d) => ({ ...d, [p.id]: 'up' }))
    const fd = new FormData()
    fd.append('k', k); fd.append('speaker', speaker); fd.append('prompt_id', p.id)
    fd.append('condition', noisy ? 'noisy' : 'quiet'); fd.append('consent', 'true'); fd.append('audio', blob, `${p.id}.wav`)
    const r = await fetch('/api/pilot/recordings', { method: 'POST', body: fd })
    setDone((d) => ({ ...d, [p.id]: r.ok ? 'ok' : 'err' }))
  }

  if (err && !prompts.length) return <div className="p-6 text-center text-bad">{err}</div>
  const shown = prompts.filter((p) => lang === 'all' || p.lang === lang)
  const count = Object.values(done).filter((v) => v === 'ok').length
  return (
    <div className="mx-auto min-h-full max-w-md space-y-4 bg-paper p-4 pb-16">
      <div>
        <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-saffron-d">AI Munshi · voice pilot</div>
        <h1 className="text-2xl font-bold text-ink">Read each line the way you'd say it on site</h1>
        <div className="text-sm text-muted">Tap 🎙, speak, tap ■. Keep the phone 20–30 cm away. Self-corrections ("400… nahi, 380") are good.</div>
      </div>
      <input className="h-12 w-full rounded-xl border border-line bg-card px-4" placeholder="Your first name (lowercase, no spaces)"
        value={speaker} onChange={(e) => { const v = e.target.value.toLowerCase().replace(/[^a-z0-9]/g, ''); setSpeaker(v); localStorage.setItem('munshi.pilot.speaker', v) }} />
      <label className="flex items-start gap-3 rounded-xl bg-card p-3 text-sm">
        <input type="checkbox" className="mt-1 h-5 w-5" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
        <span>I agree that these recordings of my voice are used only to evaluate AI Munshi's accuracy for this hackathon, and I'm recording only myself.</span>
      </label>
      <div className="flex gap-2 text-sm">
        <select className="h-10 flex-1 rounded-lg border border-line bg-card px-2" value={lang} onChange={(e) => setLang(e.target.value)}>
          <option value="all">All languages</option>{Object.entries(LANG).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <button className={`h-10 rounded-lg px-3 font-semibold ${noisy ? 'bg-warn text-ink' : 'border border-line bg-card'}`} onClick={() => setNoisy(!noisy)}>
          {noisy ? '🔊 Recording in real noise' : '🤫 Quiet room'}
        </button>
      </div>
      <div className="text-sm font-semibold text-ink-2">{count} / {prompts.length} recorded</div>
      {shown.map((p) => (
        <div key={p.id} className={`flex items-center gap-3 rounded-2xl bg-card p-3 shadow-sm ${rec === p.id ? 'ring-4 ring-bad' : ''}`}>
          <button disabled={!ready || (!!rec && rec !== p.id)} onClick={() => toggle(p)}
            className={`grid h-14 w-14 shrink-0 place-items-center rounded-full text-2xl text-white disabled:opacity-30 ${rec === p.id ? 'bg-bad' : 'bg-ink'}`}>
            {rec === p.id ? '■' : '🎙'}
          </button>
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-semibold uppercase text-muted">{p.id} · {LANG[p.lang]}</div>
            <div className="text-[17px] leading-snug text-ink">{p.text}</div>
          </div>
          <div className="w-6 text-center">{done[p.id] === 'ok' ? '✅' : done[p.id] === 'up' ? '⏳' : done[p.id] === 'err' ? '⚠️' : ''}</div>
        </div>
      ))}
      {!ready && <div className="fixed inset-x-0 bottom-0 bg-ink p-3 text-center text-sm text-white">Enter your name and tick consent to start</div>}
    </div>
  )
}
