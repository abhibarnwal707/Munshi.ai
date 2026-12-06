import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, fmtMs, useEvents, type BusEvent } from '../lib/api'
import { getSession } from '../lib/auth'
import { SiteNoise, startMeter } from '../lib/noise'

type State = Record<string, any>
const inr = (v?: number | null) => (v == null ? '—' : `₹${Math.round(v).toLocaleString('en-IN')}`)
const t = (ts: number) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })

// ------------------------------------------------------------------ process flow (the deck's pipeline, live)
const STEPS = [
  { key: 'speak', icon: '🎙', label: 'Speak' }, { key: 'understand', icon: '🧠', label: 'Understand' },
  { key: 'verify', icon: '🔍', label: 'Verify' }, { key: 'readback', icon: '🔁', label: 'Read back' },
  { key: 'post', icon: '📥', label: 'Post' }, { key: 'confirm', icon: '✅', label: 'Confirm' },
] as const
type Flow = { step: number; tone: 'idle' | 'ok' | 'warn' | 'bad'; caption: string; pm?: string }

function verifyCaption(r: any, action?: string) {
  if (!r || typeof r === 'string') return `Verifying… ${action ?? ''}`
  const rb = r.readback ?? {}
  const exc = (r.exceptions ?? []).map((x: any) => String(x.type).replace(/_/g, ' ').toLowerCase())
  const what = rb.lines?.length > 1 ? rb.lines.map((l: any) => `${l.qty} ${l.uom} ${l.item}`).join(' + ') : `${rb.qty ?? '?'} ${rb.uom ?? ''} ${rb.item ?? ''}`
  return `${rb.vendor ?? 'Vendor?'} · ${what} · challan ${rb.challan_no ?? '?'}${exc.length ? ' → ' + exc.join(', ') : ' → all checks passed'}`
}

function reduceFlow(f: Flow, e: BusEvent): Flow {
  switch (e.kind) {
    case 'session_start': return { step: -1, tone: 'idle', caption: `${e.user ?? 'Supervisor'} started a session (${e.lang})` }
    case 'user_turn': return f.step === 3 ? { ...f, caption: `Supervisor: “${e.text}”` } : { step: 1, tone: 'ok', caption: `Supervisor: “${e.text}”` }
    case 'tool_result':
      if (e.name === 'match_delivery') {
        const tone = e.next_action === 'PROCEED' ? 'ok' : e.next_action === 'BLOCK' ? 'bad' : 'warn'
        return { ...f, step: 2, tone, caption: verifyCaption(e.result, e.next_action) }
      }
      if (e.name === 'read_challan') return { ...f, step: 1, tone: 'ok', caption: 'Reading the challan photo with Gemini Flash…' }
      return f
    case 'agent_turn': return f.step === 2 && f.tone !== 'bad' ? { ...f, step: 3, caption: `Munshi: “${e.text}”` } : { ...f, caption: `Munshi: “${e.text}”` }
    case 'commit': return e.ok ? { ...f, step: 4, tone: 'ok', caption: 'Posted to GRN, inventory and ledger' } : { ...f, tone: 'bad', caption: `Not saved: ${e.code}` }
    case 'substep': return e.name === 'create_grn' ? { ...f, step: 5, tone: 'ok', caption: `${e.detail} created` } : f
    case 'approval_requested': return { ...f, step: 5, tone: 'warn', pm: 'pending', caption: 'Exception sent to the project manager' }
    case 'human_decision': return { ...f, step: 5, pm: e.decision, tone: e.decision === 'approved' ? 'ok' : 'bad', caption: `${e.by} ${e.decision} GRN #${e.grn_no}${e.note ? ` · “${e.note}”` : ''}` }
    default: return f
  }
}

function FlowGraphic({ f }: { f: Flow }) {
  const toneBg = { idle: 'bg-ink/10 text-muted', ok: 'bg-ok text-white', warn: 'bg-warn text-white', bad: 'bg-bad text-white' }
  return (
    <div className="rounded-2xl bg-card p-5 shadow-sm">
      <div className="mb-4 flex items-center justify-between">
        <div className="text-sm font-bold uppercase tracking-wide text-ink-2">Live entry</div>
        <div className="text-xs text-muted">spoken instruction → verified, confirmed transaction</div>
      </div>
      <div className="flex items-center">
        {STEPS.map((s, i) => {
          const done = i < f.step, active = i === f.step
          return (
            <div key={s.key} className="flex flex-1 items-center last:flex-none">
              <div className="flex flex-col items-center gap-1.5">
                <div className={`grid h-14 w-14 place-items-center rounded-2xl text-2xl transition-all duration-300 ${active ? toneBg[f.tone] + ' scale-110 shadow-lg' : done ? 'bg-ok/15' : 'bg-ink/5 grayscale'}`}>{s.icon}</div>
                <div className={`text-xs font-semibold ${active ? 'text-ink' : done ? 'text-ok' : 'text-muted'}`}>{s.label}</div>
              </div>
              {i < STEPS.length - 1 && <div className={`mx-2 h-1 flex-1 rounded-full transition-colors duration-300 ${i < f.step ? 'bg-ok' : 'bg-line'}`} />}
            </div>
          )
        })}
        <div className="ml-4 flex flex-col items-center gap-1.5 border-l border-line pl-4">
          <div className={`grid h-14 w-14 place-items-center rounded-2xl text-2xl ${f.pm === 'pending' ? 'animate-pulse bg-warn text-white' : f.pm === 'approved' ? 'bg-ok text-white' : f.pm === 'rejected' ? 'bg-bad text-white' : 'bg-ink/5 grayscale'}`}>👤</div>
          <div className="text-xs font-semibold text-muted">PM {f.pm ?? ''}</div>
        </div>
      </div>
      <div className="mt-4 min-h-[1.5rem] rounded-lg bg-paper px-3 py-2 text-[15px] text-ink">{f.caption || 'Waiting for the supervisor to speak…'}</div>
    </div>
  )
}

// ------------------------------------------------------------------ story feed (readable) + technical log
function Bubble({ side, who, text, ts, dark }: { side: 'left' | 'right'; who: string; text: string; ts: number; dark?: boolean }) {
  return (
    <div className={`slide-in flex ${side === 'right' ? 'justify-end' : 'justify-start'}`}>
      <div className={`max-w-[80%] rounded-2xl px-4 py-2 ${dark ? 'rounded-bl-md bg-ink text-white' : 'rounded-br-md bg-paper text-ink'}`}>
        <div className={`text-[11px] ${dark ? 'text-white/50' : 'text-muted'}`}>{who} · {t(ts)}</div>
        <div className="text-[15px] leading-snug">{text}</div>
      </div>
    </div>
  )
}
function StoryItem({ e }: { e: BusEvent }) {
  if (e.kind === 'user_turn') return <Bubble side="right" who="Supervisor" text={e.text} ts={e.ts} />
  if (e.kind === 'agent_turn') return <Bubble side="left" who="Munshi" text={e.text} ts={e.ts} dark />
  const chip = (icon: string, text: string, tone: string) => (
    <div className="flex justify-center py-1"><span className={`rounded-full px-3 py-1 text-xs font-semibold ${tone}`}>{icon} {text}</span></div>
  )
  if (e.kind === 'tool_result' && e.name === 'match_delivery') {
    const tone = e.next_action === 'PROCEED' ? 'bg-ok/15 text-ok' : e.next_action === 'BLOCK' ? 'bg-bad/15 text-bad' : 'bg-warn/15 text-warn'
    return chip('🔍', verifyCaption(e.result, e.next_action), tone)
  }
  if (e.kind === 'tool_result' && e.name === 'read_challan') return chip('📄', 'Challan photo read', 'bg-ink/5 text-ink-2')
  if (e.kind === 'commit') return e.ok ? null : chip('✋', `Not saved (${e.code}) — user said “${e.user_words ?? ''}”`, 'bg-bad/15 text-bad')
  if (e.kind === 'substep' && e.name === 'create_grn') return chip('📥', `${e.detail} posted`, 'bg-ok/15 text-ok')
  if (e.kind === 'approval_requested') return chip('📨', 'Sent to PM for approval', 'bg-warn/15 text-warn')
  if (e.kind === 'human_decision') return chip('👤', `${e.by} ${e.decision} GRN #${e.grn_no}${e.note ? ` · “${e.note}”` : ''}`, e.decision === 'approved' ? 'bg-ok text-white' : 'bg-bad text-white')
  if (e.kind === 'interrupted') return chip('⏸', 'Supervisor interrupted', 'bg-ink/5 text-muted')
  if (e.kind === 'photo') return chip('📷', `${e.photo_kind} photo uploaded`, 'bg-ink/5 text-ink-2')
  if (e.kind === 'session_start') return chip('▶', `${e.user ?? 'Supervisor'} started a session`, 'bg-ink/5 text-muted')
  return null
}
function TechRow({ e, args }: { e: BusEvent; args?: Record<string, any> }) {
  if (!['tool_result', 'substep', 'rule', 'commit', 'latency', 'interrupted', 'human_decision', 'error'].includes(e.kind)) return null
  const right = e.latency_ms != null ? fmtMs(e.latency_ms) : ''
  let text = ''
  if (e.kind === 'tool_result') text = `🔧 ${e.name}(${args ? Object.entries(args).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(', ') : ''}) → ${e.next_action ?? (e.ok === false ? 'error' : 'ok')}`
  if (e.kind === 'substep') text = `   ${e.ok ? '✓' : '!'} ${e.name} · ${e.detail}`
  if (e.kind === 'rule') text = `   ⚠ ${e.type} · ${e.detail}`
  if (e.kind === 'commit') text = e.ok ? `✅ commit ${e.draft_id}` : `✋ commit refused: ${e.code} (user said “${e.user_words ?? ''}”)`
  if (e.kind === 'latency') text = '⏱ end of speech → first audio'
  if (e.kind === 'interrupted') text = '⏸ barge-in: agent audio flushed'
  if (e.kind === 'human_decision') text = `👤 ${e.by} ${e.decision} GRN #${e.grn_no}`
  if (e.kind === 'error') text = `⚠ ${e.code}: ${e.message}`
  return (
    <div className="flex gap-2 px-1 py-[2px] font-mono text-[12px] text-white/80">
      <span className="w-16 shrink-0 text-white/30">{t(e.ts)}</span><span className="min-w-0 flex-1 break-words">{text}</span><span className="tabular text-emerald-300">{right}</span>
    </div>
  )
}

// ------------------------------------------------------------------ small widgets
function Kpi({ icon, label, value, sub, tone = 'bg-ink/5', children }: { icon: string; label: string; value: React.ReactNode; sub?: React.ReactNode; tone?: string; children?: React.ReactNode }) {
  return (
    <div className="flex items-center gap-4 rounded-2xl bg-card p-4 shadow-sm">
      <div className={`grid h-12 w-12 shrink-0 place-items-center rounded-xl text-2xl ${tone}`}>{icon}</div>
      <div className="min-w-0 flex-1">
        <div className="text-[11px] font-semibold uppercase tracking-wide text-muted">{label}</div>
        <div className="tabular text-2xl font-extrabold text-ink">{value}</div>
        {sub && <div className="truncate text-xs text-muted">{sub}</div>}
      </div>
      {children}
    </div>
  )
}
function Spark({ vals }: { vals: number[] }) {
  if (vals.length < 2) return null
  const max = Math.max(1500, ...vals), w = 90, h = 34
  const pts = vals.map((v, i) => `${(i / (vals.length - 1)) * w},${h - (v / max) * h}`).join(' ')
  return (
    <svg width={w} height={h} className="shrink-0 overflow-visible">
      <line x1="0" x2={w} y1={h - (1000 / max) * h} y2={h - (1000 / max) * h} stroke="#138a4a" strokeDasharray="3 3" />
      <polyline points={pts} fill="none" stroke="#f07a1a" strokeWidth="2" strokeLinejoin="round" />
    </svg>
  )
}
function Gauge({ label, value, max, right, tone }: { label: string; value: number; max: number; right: string; tone: string }) {
  return (
    <div className="py-1.5">
      <div className="mb-1 flex justify-between text-sm"><span className="text-ink">{label}</span><span className="tabular text-muted">{right}</span></div>
      <div className="h-2.5 overflow-hidden rounded-full bg-ink/10"><div className={`h-full rounded-full ${tone} transition-[width] duration-500`} style={{ width: `${Math.max(3, Math.min(100, (value / Math.max(max, 1)) * 100))}%` }} /></div>
    </div>
  )
}
function StatusChip({ g }: { g: any }) {
  const [label, tone] = g.status === 'reversed' ? ['reversed', 'bg-ink/10 text-muted']
    : g.approval_status === 'pending' ? ['PM pending', 'bg-warn text-white']
    : g.approval_status === 'approved' ? ['approved', 'bg-ok text-white']
    : g.approval_status === 'rejected' ? ['payment hold', 'bg-bad text-white']
    : ['posted', 'bg-ok/15 text-ok']
  return <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold ${tone}`}>{label}</span>
}

// ------------------------------------------------------------------ page
export default function Console() {
  const [params, setParams] = useSearchParams()
  const me = getSession()?.user
  const isAdmin = (me?.role as string) === 'admin'
  const site = (isAdmin && params.get('site')) || me?.site || 'PNQ-B'
  const [state, setState] = useState<State | null>(null)
  const [audit, setAudit] = useState<any[]>([])
  const [events, setEvents] = useState<BusEvent[]>([])
  const [flow, setFlow] = useState<Flow>({ step: -1, tone: 'idle', caption: '' })
  const [tech, setTech] = useState(false)
  const [drawer, setDrawer] = useState(false)
  const [noiseOn, setNoiseOn] = useState(false)
  const [noiseLevel, setNoiseLevel] = useState(0.6)
  const [db, setDb] = useState<number | null>(null)
  const [pin, setPin] = useState('')
  const args = useRef(new Map<number, Record<string, any>>())
  const noise = useRef(new SiteNoise())
  const meterStop = useRef<null | (() => void)>(null)
  const feedEnd = useRef<HTMLDivElement>(null)
  const refreshT = useRef<number | undefined>(undefined)

  const refresh = useCallback(() => {
    clearTimeout(refreshT.current)
    refreshT.current = window.setTimeout(async () => {
      const [s, a] = await Promise.all([api(`/api/console/state?site=${site}`), api<any[]>(`/api/audit?site=${site}&limit=14`)])
      setState(s); setAudit(a)
    }, 250)
  }, [site])
  useEffect(() => { refresh() }, [refresh])

  const live = useEvents((e) => {
    if (e.kind === 'tool_call') { args.current.set(e.id, e.args); return }
    if (e.kind === 'demo_reset') { setEvents([]); setFlow({ step: -1, tone: 'idle', caption: '' }); refresh(); return }
    if (e.site && e.site !== site) return
    setFlow((f) => reduceFlow(f, e))
    if (['ledger_changed', 'human_decision', 'commit', 'latency', 'approval_requested'].includes(e.kind)) refresh()
    setEvents((l) => [...l, e].slice(-300))
  })
  useEffect(() => { feedEnd.current?.scrollIntoView({ block: 'end' }) }, [events, tech])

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
  const story = useMemo(() => events.filter((e) => e.kind !== 'tool_call'), [events])
  const dbShown = db == null ? null : Math.round(db + 100)

  return (
    <div className="flex min-h-full flex-col bg-paper">
      <header className="flex items-center gap-4 bg-ink px-6 py-3 text-white">
        <div className="text-[11px] font-semibold uppercase leading-tight tracking-[0.18em] text-saffron">AI Munshi<br /><span className="text-white/60">Ops Console</span></div>
        {isAdmin ? <div className="flex rounded-xl bg-white/10 p-1">
          {[['PNQ-B', 'Pune · Tower B'], ['MAA-C', 'Chennai · Tower C']].map(([code, label]) => (
            <button key={code} onClick={() => setParams({ site: code })} className={`rounded-lg px-4 py-1.5 text-sm font-semibold ${site === code ? 'bg-white text-ink' : 'text-white/70'}`}>{label}</button>
          ))}
        </div> : <div className="rounded-xl bg-white/10 px-4 py-1.5 text-sm font-semibold">{site === 'MAA-C' ? 'Chennai · Tower C' : 'Pune · Tower B'}</div>}
        <div className="ml-auto flex items-center gap-3 text-sm">
          <span className={`flex items-center gap-2 rounded-full px-3 py-1 ${live ? 'bg-ok/20 text-emerald-200' : 'bg-bad/30'}`}><span className={`h-2 w-2 rounded-full ${live ? 'animate-pulse bg-emerald-300' : 'bg-red-300'}`} />{live ? 'live' : 'offline'}</span>
          <button onClick={() => setDrawer(true)} className="rounded-full bg-saffron px-4 py-1.5 font-semibold">🎛 Demo tools{noiseOn ? ' · noise on' : ''}</button>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1600px] space-y-5 p-5">
        <div className="grid grid-cols-4 gap-4">
          <Kpi icon="🚚" label="Deliveries today" value={k.entries_today ?? 0} sub={`${inr(k.value_today_inr)} received`} tone="bg-ok/15" />
          <Kpi icon="⏳" label="Waiting for PM" value={k.pending_approvals ?? 0} sub="exceptions to approve" tone={k.pending_approvals ? 'bg-warn/20' : 'bg-ink/5'} />
          <Kpi icon="🛡" label="Exceptions caught · 30 days" value={k.exceptions_30d ?? 0} sub={`${inr(k.value_flagged_30d_inr)} at risk, decided`} tone="bg-saffron/15" />
          <Kpi icon="⏱" label="Response time (p50)" value={fmtMs(k.latency_p50_ms)} sub={k.latency_n ? `p95 ${fmtMs(k.latency_p95_ms)} · ${k.latency_n} turns` + (k.latency_split?.model?.n ? ` · p50 split: wait-for-end ${fmtMs(k.latency_split.vad_wait.p50)}, tools ${fmtMs(k.latency_split.tool.p50)}, model ${fmtMs(k.latency_split.model.p50)}` : ' · incl. 1 s pause') : 'no voice turns yet'} tone="bg-sky-100">
            <Spark vals={k.latencies ?? []} />
          </Kpi>
        </div>

        <FlowGraphic f={flow} />

        <div className="grid grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)] gap-5">
          <section className="flex h-[540px] flex-col overflow-hidden rounded-2xl bg-card shadow-sm">
            <div className="flex items-center justify-between border-b border-line px-4 py-3">
              <div className="text-sm font-bold uppercase tracking-wide text-ink-2">{tech ? 'Technical log' : 'Conversation'}</div>
              <button onClick={() => setTech((v) => !v)} className="rounded-full border border-line px-3 py-1 text-xs font-semibold text-muted hover:text-ink">{tech ? '💬 Story view' : '🔧 Show tool calls & latency'}</button>
            </div>
            <div className={`min-h-0 flex-1 space-y-1.5 overflow-y-auto p-4 ${tech ? 'bg-[#0d1424]' : ''}`}>
              {story.length === 0 && <div className="mt-24 text-center text-muted">Open <b>/site</b> on a phone and start talking.</div>}
              {tech ? story.map((e) => <TechRow key={e.id} e={e} args={e.call_id ? args.current.get(e.call_id) : undefined} />)
                : story.map((e) => <StoryItem key={e.id} e={e} />)}
              <div ref={feedEnd} />
            </div>
          </section>

          <aside className="space-y-5">
            <div className="rounded-2xl bg-card p-4 shadow-sm">
              <div className="mb-2 text-sm font-bold uppercase tracking-wide text-ink-2">Today's deliveries · PO schedule</div>
              {(state?.plan ?? []).length === 0 && <div className="text-sm text-muted">Nothing scheduled today.</div>}
              {(state?.plan ?? []).map((p: any) => (
                <Gauge key={p.po_no + p.item} label={`${p.vendor.split(' ')[0]} · ${p.item}`} value={p.received} max={p.due}
                  right={`${p.received}/${p.due} ${p.uom}${p.status === 'fulfilled' ? (p.received < p.due ? ' · short' : ' ✓') : ' · awaited'}`}
                  tone={p.status === 'fulfilled' ? (p.received < p.due ? 'bg-warn' : 'bg-ok') : 'bg-ink/25'} />
              ))}
            </div>
            <div className="rounded-2xl bg-card p-4 shadow-sm">
              <div className="mb-2 flex justify-between text-sm font-bold uppercase tracking-wide text-ink-2"><span>Stock</span><span className="text-xs font-normal normal-case text-muted">days of use left</span></div>
              {(state?.stock ?? []).map((s: any) => (
                <Gauge key={s.item} label={s.item} value={s.days_left ?? 0} max={14} right={`${Number(s.stock).toLocaleString('en-IN')} ${s.uom} · ${s.days_left ?? '—'} d`}
                  tone={s.days_left < 4 ? 'bg-bad' : s.days_left < 7 ? 'bg-warn' : 'bg-ok'} />
              ))}
            </div>
          </aside>
        </div>

        <div className="grid grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)] gap-5">
          <section className="rounded-2xl bg-card p-4 shadow-sm">
            <div className="mb-2 text-sm font-bold uppercase tracking-wide text-ink-2">Goods receipts</div>
            <div className="divide-y divide-line">
              {(state?.grns ?? []).slice(0, 8).map((g: any) => (
                <div key={g.grn_id} className={`flex items-center gap-3 py-2 text-sm ${g.status === 'reversed' ? 'opacity-50' : ''}`}>
                  <span className="tabular w-14 font-bold">#{g.grn_no}</span>
                  <span className="min-w-0 flex-1 truncate"><b>{g.vendor.split(' ')[0]}</b> · {g.lines.map((l: any) => `${l.qty} ${l.uom} ${l.item}`).join(' + ')} <span className="text-muted">· challan {g.challan_no} · {g.created_by.split(' ')[0]}</span></span>
                  <span className="tabular text-muted">{inr(g.value_inr)}</span>
                  <StatusChip g={g} />
                </div>
              ))}
            </div>
          </section>
          <section className="rounded-2xl bg-card p-4 shadow-sm">
            <div className="mb-2 text-sm font-bold uppercase tracking-wide text-ink-2">Audit trail</div>
            <div className="space-y-1.5">
              {audit.map((a) => (
                <div key={a.id} className="flex gap-2 text-[13px]">
                  <span className="mt-0.5 shrink-0">{a.action.includes('approved') ? '✅' : a.action.includes('rejected') ? '⛔' : a.action.includes('reversed') ? '↩️' : a.action.includes('duplicate') ? '🚫' : a.action.includes('approval_requested') ? '📨' : a.action.includes('attendance') ? '👷' : '📥'}</span>
                  <span className="min-w-0 flex-1"><b>{a.actor}</b> · {a.summary}</span>
                  <span className="shrink-0 text-xs text-muted">{new Date(a.at).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}</span>
                </div>
              ))}
            </div>
          </section>
        </div>
      </main>

      {drawer && (
        <div className="fixed inset-0 z-40 flex justify-end bg-black/30" onClick={() => setDrawer(false)}>
          <div className="h-full w-[360px] space-y-4 overflow-y-auto bg-paper p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between"><div className="text-lg font-bold">Demo tools</div><button onClick={() => setDrawer(false)}>✕</button></div>
            <div className="rounded-2xl bg-ink p-4 text-white">
              <div className="flex items-center justify-between font-semibold"><span>🏗 Site noise</span>
                <button onClick={toggleNoise} className={`rounded-full px-3 py-1 text-xs font-bold ${noiseOn ? 'bg-bad' : 'bg-saffron'}`}>{noiseOn ? 'Stop' : 'Play'}</button></div>
              <input type="range" min={0} max={1} step={0.05} value={noiseLevel} className="mt-3 w-full accent-saffron"
                onChange={(e) => { const v = +e.target.value; setNoiseLevel(v); noise.current.setLevel(v) }} />
              <div className="mt-2 flex items-end gap-2"><div className="tabular text-4xl font-black">{dbShown ?? '—'}</div><div className="pb-1 text-xs text-white/60">dB (mic, relative)</div></div>
              <div className="mt-1 h-2 rounded bg-white/10"><div className="h-2 rounded bg-saffron" style={{ width: `${Math.max(0, Math.min(100, ((dbShown ?? 0) - 30) * 1.6))}%` }} /></div>
              <div className="mt-2 text-[11px] text-white/50">Mixer rumble, jackhammer, grinder and reversing beeper through the speakers.</div>
            </div>
            <div className="rounded-2xl bg-card p-4 text-sm">
              <div className="mb-2 font-semibold">Reset demo data</div>
              <div className="mb-2 text-xs text-muted">Restores 30 days of history; next GRN #1027; today's trucks open.</div>
              <div className="flex gap-2"><input value={pin} onChange={(e) => setPin(e.target.value)} placeholder="PIN" className="w-24 rounded border border-line px-2 py-1" />
                <button onClick={reset} className="flex-1 rounded bg-ink px-3 py-1 font-semibold text-white">Reset</button></div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
