import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, fmtMs, useEvents, type BusEvent } from '../lib/api'
import { SiteNoise, startMeter } from '../lib/noise'

type State = Record<string, any>

function LogRow({ e, args }: { e: BusEvent; args?: Record<string, any> }) {
  const time = new Date(e.ts * 1000).toLocaleTimeString([], { hour12: false })
  let icon = '·', text: React.ReactNode = e.kind, cls = 'text-white/70', right: React.ReactNode = null
  switch (e.kind) {
    case 'session_start': icon = '▶'; text = <>session {e.session_id} · {e.site} · {e.lang} · {e.model}{e.ptt ? ' · PTT' : ''}</>; cls = 'text-white/50'; break
    case 'session_end': icon = '■'; text = <>session ended ({e.seconds}s)</>; cls = 'text-white/40'; break
    case 'user_turn': icon = '🎙'; text = <span className="text-white">“{e.text}”</span>; break
    case 'agent_turn': icon = '🗣'; text = <span className="text-sky-200">“{e.text}”</span>; break
    case 'interrupted': icon = '⏸'; text = 'user barged in, agent audio stopped'; cls = 'text-amber-300'; break
    case 'tool_result':
      icon = e.ok === false ? '✗' : '🔧'
      text = <><b className="text-white">{e.name}</b><span className="text-white/50">({args ? Object.entries(args).filter(([, v]) => v !== '' && v !== false && v != null).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(', ') : ''})</span>
        {e.next_action && <span className={`ml-2 rounded px-1.5 text-xs font-bold ${e.next_action === 'PROCEED' ? 'bg-emerald-600' : e.next_action === 'BLOCK' ? 'bg-red-600' : 'bg-amber-600'}`}>{e.next_action}</span>}</>
      right = fmtMs(e.latency_ms); cls = 'text-emerald-300'; break
    case 'substep': icon = e.ok ? '  ✓' : '  !'; text = <><span className={e.ok ? 'text-emerald-300' : 'text-red-300'}>{e.name}</span> <span className="text-white/50">· {e.detail}</span></>; break
    case 'rule': icon = '  ⚠'; text = <><b>{e.type}</b> · {e.detail}</>; cls = e.severity === 'info' ? 'text-white/60' : 'text-amber-300'; break
    case 'commit': icon = e.ok ? '✅' : '✋'
      text = e.ok ? <>commit_entry {e.draft_id} {e.via === 'tap' ? '(tapped Confirm)' : <>after user said “{e.user_words}”</>}</>
        : <>commit refused: <b>{e.code}</b>{e.user_words != null && <> · user said “{e.user_words}”, model passed “{e.model_words}”</>}</>
      cls = e.ok ? 'text-emerald-300' : 'text-red-300'; break
    case 'approval_requested': icon = '→'; text = <>request_approval sent to PM (delivery {e.delivery_id}) · Pub/Sub munshi-exceptions</>; cls = 'text-amber-300'; break
    case 'human_decision': icon = '👤'; text = <><b>PM {e.decision}</b> GRN #{e.grn_no} · {e.by}{e.note ? ` · “${e.note}”` : ''}</>; cls = 'bg-saffron/25 text-white rounded'; break
    case 'latency': icon = '⏱'; text = <>end of speech → first audio</>; right = fmtMs(e.latency_ms); cls = e.latency_ms < 1000 ? 'text-emerald-300' : e.latency_ms <= 1500 ? 'text-amber-300' : 'text-red-300'; break
    case 'photo': icon = '📷'; text = <>{e.photo_kind} photo {e.photo_id}</>; break
    case 'error': icon = '⚠'; text = <>{e.code}: {e.message}</>; cls = 'text-red-300'; break
    case 'demo_reset': icon = '↺'; text = 'demo data reset'; break
    default: return null
  }
  return (
    <div className={`slide-in flex gap-2 px-3 py-[3px] font-mono text-[12.5px] leading-snug ${cls}`}>
      <span className="w-[58px] shrink-0 text-white/30">{time}</span>
      <span className="w-5 shrink-0">{icon}</span>
      <span className="min-w-0 flex-1 break-words">{text}</span>
      {right && <span className="tabular shrink-0 text-white/80">{right}</span>}
    </div>
  )
}

function Tile({ label, value, sub }: { label: string; value: React.ReactNode; sub?: string }) {
  return (
    <div className="rounded-xl bg-card p-3 shadow-sm">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-muted">{label}</div>
      <div className="tabular mt-1 text-2xl font-extrabold text-ink">{value}</div>
      {sub && <div className="text-xs text-muted">{sub}</div>}
    </div>
  )
}

export default function Console() {
  const [params] = useSearchParams()
  const site = params.get('site') ?? 'PNQ-B'
  const [log, setLog] = useState<BusEvent[]>([])
  const [state, setState] = useState<State | null>(null)
  const [lats, setLats] = useState<number[]>([])
  const [tokens, setTokens] = useState({ prompt: 0, response: 0 })
  const [health, setHealth] = useState<any>(null)
  const [noiseOn, setNoiseOn] = useState(false)
  const [noiseLevel, setNoiseLevel] = useState(0.6)
  const [db, setDb] = useState<number | null>(null)
  const [pin, setPin] = useState('')
  const args = useRef(new Map<number, Record<string, any>>())
  const noise = useRef(new SiteNoise())
  const meterStop = useRef<null | (() => void)>(null)
  const logEnd = useRef<HTMLDivElement>(null)
  const refreshT = useRef<number | undefined>(undefined)

  const refresh = useCallback(() => {
    clearTimeout(refreshT.current)
    refreshT.current = window.setTimeout(async () => setState(await api(`/api/console/state?site=${site}`)), 250)
  }, [site])

  useEffect(() => { refresh(); api('/api/health').then(setHealth).catch(() => setHealth({ ok: false })) }, [refresh])
  const sse = useEvents((e) => {
    if (e.kind === 'tool_call') { args.current.set(e.id, e.args); return }
    if (e.kind === 'demo_reset') { setLog([]); setLats([]); refresh(); return }
    if (e.kind === 'usage') { setTokens((t) => ({ prompt: Math.max(t.prompt, e.prompt_tokens ?? 0), response: Math.max(t.response, e.response_tokens ?? 0) })); return }
    if (e.kind === 'latency' && e.latency_ms) setLats((l) => [...l, e.latency_ms].slice(-60))
    if (['ledger_changed', 'human_decision', 'commit', 'latency', 'approval_requested'].includes(e.kind)) refresh()
    setLog((l) => [...l, e].slice(-400))
  })
  useEffect(() => { logEnd.current?.scrollIntoView({ block: 'end' }) }, [log])

  async function toggleNoise() {
    if (noise.current.running) { noise.current.stop(); setNoiseOn(false); return }
    noise.current.start(noiseLevel); setNoiseOn(true)
    if (!meterStop.current) meterStop.current = await startMeter((v) => setDb(v)).catch(() => null)
  }
  async function reset() {
    await api('/api/demo/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pin }) })
    setPin('')
  }

  const k = state?.kpis ?? {}
  const sorted = [...lats].sort((a, b) => a - b)
  const pct = (p: number) => (sorted.length ? sorted[Math.round((p / 100) * (sorted.length - 1))] : null)
  const maxLat = Math.max(1500, ...lats)
  const dbShown = db == null ? null : Math.round(db + 100) // relative scale: 0 dBFS -> 100

  return (
    <div className="flex h-full flex-col bg-paper">
      <header className="flex items-center gap-4 bg-ink px-5 py-3 text-white">
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-saffron">AI Munshi · Ops Console</div>
          <div className="text-lg font-bold">{state?.site?.name ?? '…'} <span className="font-normal text-white/60">· {state?.site?.city}</span></div>
        </div>
        <div className="ml-auto flex items-center gap-3 text-sm">
          <span className={`rounded-full px-3 py-1 ${sse ? 'bg-ok' : 'bg-bad'}`}>{sse ? 'live' : 'offline'}</span>
          <span className="text-white/60">{health?.live_model} · {health?.vision_model}</span>
        </div>
      </header>

      <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)_300px] gap-4 p-4">
        {/* action log */}
        <section className="flex min-h-0 flex-col overflow-hidden rounded-2xl bg-[#0d1424] shadow-lg">
          <div className="flex items-center justify-between border-b border-white/10 px-4 py-2 text-sm font-semibold text-white/80">
            <span>Action log</span><span className="text-xs font-normal text-white/40">every tool call, rule, commit and human decision</span>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto py-2">
            {log.map((e) => <LogRow key={e.id} e={e} args={e.call_id ? args.current.get(e.call_id) : undefined} />)}
            <div ref={logEnd} />
          </div>
        </section>

        {/* metrics + ledger */}
        <section className="flex min-h-0 flex-col gap-4 overflow-y-auto">
          <div className="grid grid-cols-3 gap-3">
            <Tile label="Latency p50" value={fmtMs(pct(50))} sub={`p95 ${fmtMs(pct(95))} · n=${lats.length}`} />
            <Tile label="Entries today" value={k.entries_today ?? 0} sub={`auto-completed ${k.auto_completed_pct ?? '—'}%`} />
            <Tile label="Exceptions caught" value={k.exceptions_caught ?? 0} sub={`commits refused ${k.commits_rejected ?? 0}/${k.commit_attempts ?? 0}`} />
          </div>
          <div className="rounded-2xl bg-card p-4 shadow-sm">
            <div className="mb-2 flex justify-between text-sm font-semibold"><span>Per-turn latency</span><span className="text-xs font-normal text-muted">end of speech → first audio (client-measured)</span></div>
            <svg viewBox={`0 0 ${Math.max(lats.length, 20) * 14} 90`} className="h-28 w-full" preserveAspectRatio="none">
              <line x1="0" x2="100%" y1={90 - (1000 / maxLat) * 85} y2={90 - (1000 / maxLat) * 85} stroke="#138a4a" strokeDasharray="4 4" strokeWidth="1" />
              {lats.map((v, i) => (
                <rect key={i} x={i * 14 + 2} width="10" y={90 - (v / maxLat) * 85} height={(v / maxLat) * 85} rx="2"
                  fill={v < 1000 ? '#138a4a' : v <= 1500 ? '#b7791f' : '#c0262d'} />
              ))}
            </svg>
            <div className="text-xs text-muted">Dashed line = 1 s target. Includes the deliberate {health?.vad_silence_ms ?? '—'} ms end-of-sentence pause (VAD). Tokens this session: {tokens.prompt.toLocaleString()} in / {tokens.response.toLocaleString()} out.</div>
          </div>
          <div className="rounded-2xl bg-card p-4 shadow-sm">
            <div className="mb-2 text-sm font-semibold">Goods receipts (GRN)</div>
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs uppercase text-muted"><th>GRN</th><th>Vendor · item</th><th className="text-right">Qty</th><th>Challan</th><th>Status</th></tr></thead>
              <tbody>
                {(state?.deliveries ?? []).slice(0, 9).map((d: any) => (
                  <tr key={d.delivery_id} className={`border-t border-line ${d.status === 'reversed' ? 'text-muted line-through' : ''}`}>
                    <td className="tabular py-1.5 font-semibold">#{d.grn_no}</td>
                    <td>{d.vendor.split(' ')[0]} · {d.item}</td>
                    <td className="tabular text-right">{d.qty_accepted} {d.uom}</td>
                    <td className="tabular">{d.challan_no}</td>
                    <td>
                      {d.status === 'reversed' ? <span className="rounded bg-muted/20 px-1.5 text-xs no-underline">reversed</span>
                        : d.approval_status === 'pending' ? <span className="rounded bg-warn px-1.5 text-xs text-white">PM pending</span>
                        : d.approval_status === 'approved' ? <span className="rounded bg-ok px-1.5 text-xs text-white">approved</span>
                        : d.approval_status === 'rejected' ? <span className="rounded bg-bad px-1.5 text-xs text-white">rejected · hold</span>
                        : <span className="rounded bg-ink/10 px-1.5 text-xs">posted</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {/* right rail */}
        <aside className="flex min-h-0 flex-col gap-4 overflow-y-auto">
          <div className="rounded-2xl bg-ink p-4 text-white shadow-sm">
            <div className="flex items-center justify-between text-sm font-semibold"><span>Site noise (demo)</span>
              <button onClick={toggleNoise} className={`rounded-full px-3 py-1 text-xs font-bold ${noiseOn ? 'bg-bad' : 'bg-saffron'}`}>{noiseOn ? 'Stop' : 'Play'}</button></div>
            <input type="range" min={0} max={1} step={0.05} value={noiseLevel} className="mt-3 w-full accent-saffron"
              onChange={(e) => { const v = +e.target.value; setNoiseLevel(v); noise.current.setLevel(v) }} />
            <div className="mt-2 flex items-end gap-2">
              <div className="tabular text-4xl font-black">{dbShown ?? '—'}</div><div className="pb-1 text-xs text-white/60">dB (mic, relative)</div>
            </div>
            <div className="mt-1 h-2 rounded bg-white/10"><div className="h-2 rounded bg-saffron transition-[width]" style={{ width: `${Math.max(0, Math.min(100, ((dbShown ?? 0) - 30) * 1.6))}%` }} /></div>
            <div className="mt-2 text-[11px] text-white/50">Mixer rumble, jackhammer, grinder, reversing beeper, played through the speakers.</div>
          </div>
          <div className="rounded-2xl bg-card p-4 shadow-sm">
            <div className="mb-2 text-sm font-semibold">Stock</div>
            {(state?.stock ?? []).map((s: any) => (
              <div key={s.item} className="flex justify-between border-t border-line py-1 text-sm">
                <span>{s.item}</span><span className={`tabular ${s.low ? 'font-bold text-bad' : ''}`}>{s.stock} {s.uom} · {s.days_left}d</span>
              </div>
            ))}
          </div>
          <div className="rounded-2xl bg-card p-4 text-sm shadow-sm">
            <div className="mb-2 font-semibold">Demo checklist</div>
            {[
              ['Backend + DB', health?.ok],
              ['Action log stream', sse],
              ['Next GRN is #1027', !(state?.deliveries ?? []).some((d: any) => d.grn_no >= 1027)],
              ['Noise playing', noiseOn],
            ].map(([l, ok]) => <div key={String(l)} className="flex justify-between py-0.5"><span>{l}</span><span>{ok ? '✅' : '⬜'}</span></div>)}
            <div className="mt-3 flex gap-2">
              <input value={pin} onChange={(e) => setPin(e.target.value)} placeholder="PIN" className="w-20 rounded border border-line px-2 py-1" />
              <button onClick={reset} className="flex-1 rounded bg-ink px-3 py-1 font-semibold text-white">Reset demo data</button>
            </div>
          </div>
        </aside>
      </div>
    </div>
  )
}
