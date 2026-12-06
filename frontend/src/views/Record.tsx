// Real-voice pilot (NEXT_PHASE 2.2.4): teammates read the prompts on their own phones. Each clip is captured as
// 16 kHz WAV through the same worklet as the live app and uploaded with consent. Opened via /record?k=<pilot code>.
import { useEffect, useRef, useState } from 'react'
import { EntryRecorder } from '../lib/offline'
import { Icon, Wordmark } from '../components/ui'

type Prompt = { id: string; lang: string; text: string }

export default function Record() {
  const k = new URLSearchParams(location.search).get('k') ?? ''
  const [prompts, setPrompts] = useState<Prompt[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [speaker, setSpeaker] = useState(localStorage.getItem('munshi.pilot.speaker') ?? '')
  const [consent, setConsent] = useState(false)
  const [noisy, setNoisy] = useState(false)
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

  if (err && !prompts.length) return <div className="mx-auto max-w-md p-6"><Wordmark /><p className="mt-6 flex gap-2 text-[15px] text-negative"><Icon name="alert" size={18} className="mt-0.5" />{err}</p></div>
  const shown = prompts
  const count = Object.values(done).filter((v) => v === 'ok').length
  return (
    <div className="mx-auto min-h-full max-w-md space-y-4 bg-ground px-4 pb-20 pt-[max(1rem,env(safe-area-inset-top))]">
      <Wordmark sub="Voice pilot" />
      <div>
        <h1 className="text-[24px] font-semibold leading-tight tracking-[-0.01em]">Read each line the way you’d say it on site</h1>
        <p className="mt-1.5 text-[14px] text-muted">Tap the mic, speak, tap stop. Keep the phone 20–30 cm away. Self-corrections (“400… nahi, 380”) are good.</p>
      </div>
      <div className="cut-br space-y-3 bg-surface p-4">
        <label className="block">
          <span className="mb-1.5 block text-[14px] font-medium">Your first name</span>
          <input className="h-12 w-full rounded-[3px] border border-control px-3.5 outline-none focus:border-ink" placeholder="lowercase, no spaces"
            value={speaker} onChange={(e) => { const v = e.target.value.toLowerCase().replace(/[^a-z0-9]/g, ''); setSpeaker(v); localStorage.setItem('munshi.pilot.speaker', v) }} />
        </label>
        <label className="flex items-start gap-3 text-[14px]">
          <input type="checkbox" className="mt-0.5 h-5 w-5 accent-ink" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          <span>I agree that these recordings of my voice are used only to evaluate AI Munshi’s accuracy for this hackathon, and I’m recording only myself.</span>
        </label>
        <div className="grid grid-cols-2 rounded-[4px] bg-raised p-1 text-[14px]" role="radiogroup" aria-label="Where are you recording?">
          {([[false, 'Quiet room'], [true, 'Real noise']] as const).map(([v, l]) => (
            <button key={l} role="radio" aria-checked={noisy === v} onClick={() => setNoisy(v)} className={`press h-10 rounded-[3px] font-semibold ${noisy === v ? 'bg-surface text-ink' : 'text-muted'}`}>{l}</button>
          ))}
        </div>
      </div>
      <div className="flex items-center gap-3 px-1">
        <div className="h-1.5 flex-1 bg-raised"><div className="h-1.5 bg-ink transition-[width]" style={{ width: `${prompts.length ? (count / prompts.length) * 100 : 0}%` }} /></div>
        <span className="tabular text-[13px] font-semibold">{count} of {prompts.length}</span>
      </div>
      {shown.map((p) => (
        <div key={p.id} className={`flex items-center gap-3 bg-surface p-3 ${rec === p.id ? 'outline outline-2 outline-signal' : ''}`}>
          <button disabled={!ready || (!!rec && rec !== p.id)} onClick={() => toggle(p)} aria-label={rec === p.id ? 'Stop and upload' : 'Record this line'}
            className={`press grid h-14 w-14 shrink-0 place-items-center rounded-full text-white disabled:bg-control ${rec === p.id ? 'bg-signal mic-live' : 'bg-ink'}`}>
            <Icon name={rec === p.id ? 'stop' : 'mic'} size={24} stroke={2} />
          </button>
          <div className="min-w-0 flex-1">
            <div className="text-[12px] font-semibold text-muted">{p.id}</div>
            <div className="text-[17px] leading-snug">{p.text}</div>
          </div>
          <div className="w-6 text-center">
            {done[p.id] === 'ok' ? <Icon name="check" className="text-positive" /> : done[p.id] === 'up' ? <Icon name="clock" className="text-muted" /> : done[p.id] === 'err' ? <Icon name="alert" className="text-negative" /> : null}
          </div>
        </div>
      ))}
      {!ready && <div className="fixed inset-x-0 bottom-0 bg-ink px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3 text-center text-[14px] font-medium text-white">Enter your name and tick consent to start</div>}
    </div>
  )
}
