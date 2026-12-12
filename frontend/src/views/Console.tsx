import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, fmtMs, useEvents, type BusEvent } from '../lib/api'
import { getSession } from '../lib/auth'
import { SiteNoise, startMeter } from '../lib/noise'
import { Button, Icon, Pill, Wordmark, inr as inrFmt } from '../components/ui'

type State = Record<string, any>
const inr = inrFmt
const t = (ts: number) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })

// ------------------------------------------------------------------ process flow (the deck's pipeline, live)
const STEPS = [
  { key: 'speak', label: 'Spoken' }, { key: 'understand', label: 'Understood' },
  { key: 'verify', label: 'Verified' }, { key: 'readback', label: 'Read back' },
  { key: 'post', label: 'Posted' }, { key: 'confirm', label: 'Confirmed' },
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
  const activeBg = { idle: 'bg-ink text-white', ok: 'bg-signal text-white', warn: 'bg-amber text-ink', bad: 'bg-negative text-white' }
  const pmTone = f.pm === 'pending' ? 'bg-amber text-ink' : f.pm === 'approved' ? 'bg-positive text-white' : f.pm === 'rejected' ? 'bg-negative text-white' : 'bg-raised text-muted'
  return (
    <section className="cut-br overflow-hidden bg-surface" aria-label="Live entry">
      <div className="flex items-baseline justify-between px-5 pb-3 pt-4">
        <h2 className="text-[16px] font-semibold">Live entry</h2>
        <span className="text-[13px] text-muted">From the supervisor’s words to a confirmed transaction</span>
      </div>
      <ol className="grid grid-cols-[repeat(6,minmax(0,1fr))_minmax(0,0.9fr)] gap-1 px-5">
        {STEPS.map((s, i) => {
          const done = i < f.step, active = i === f.step
          return (
            <li key={s.key} className={`flex h-12 items-center justify-center gap-1.5 text-[14px] font-semibold transition-colors duration-300 ${active ? activeBg[f.tone] : done ? 'bg-ink/85 text-white' : 'bg-raised text-muted'} ${i === 0 ? 'cut-tl' : ''}`}>
              {done && <Icon name="check" size={16} stroke={2.25} />}{s.label}
            </li>
          )
        })}
        <li className={`ml-2 flex h-12 items-center justify-center gap-1.5 text-[14px] font-semibold ${pmTone} ${f.pm === 'pending' ? 'blink' : ''}`}>
          <Icon name="user" size={16} />PM {f.pm === 'pending' ? 'deciding' : f.pm ?? ''}
        </li>
      </ol>
      <div className="mx-5 mb-5 mt-3 flex min-h-[44px] items-center gap-2 bg-ground px-4 py-2.5 text-[15px]">
        <span className={`h-2 w-2 shrink-0 rounded-full ${f.step < 0 ? 'bg-steel' : 'bg-signal'}`} />
        {f.caption || 'Waiting for the supervisor to speak…'}
      </div>
    </section>
  )
}

// ------------------------------------------------------------------ story feed (readable) + technical log
function Bubble({ side, who, text, ts, dark }: { side: 'left' | 'right'; who: string; text: string; ts: number; dark?: boolean }) {
  return (
    <div className={`slide-in flex ${side === 'right' ? 'justify-end' : 'justify-start'}`}>
      <div className={`max-w-[80%] px-4 py-2 ${dark ? 'rounded-[14px] rounded-bl-[3px] bg-ink text-white' : 'rounded-[14px] rounded-br-[3px] bg-ground text-ink'}`}>
        <div className={`text-[12px] ${dark ? 'text-white/55' : 'text-muted'}`}>{who} · <span className="tabular">{t(ts)}</span></div>
        <div className="text-[15px] leading-snug">{text}</div>
      </div>
    </div>
  )
}
function StoryItem({ e }: { e: BusEvent }) {
  if (e.kind === 'user_turn') return <Bubble side="right" who="Supervisor" text={e.text} ts={e.ts} />
  if (e.kind === 'agent_turn') return <Bubble side="left" who="Munshi" text={e.text} ts={e.ts} dark />
  const chip = (text: string, tone: 'positive' | 'negative' | 'warning' | 'neutral', strong = false) => (
    <div className="flex justify-center py-1"><span className={`max-w-[90%] rounded-[3px] px-3 py-1 text-center text-[13px] font-medium ${strong ? (tone === 'positive' ? 'bg-positive text-white' : 'bg-negative text-white') : tone === 'positive' ? 'bg-pos-bg text-pos-ink' : tone === 'negative' ? 'bg-neg-bg text-neg-ink' : tone === 'warning' ? 'bg-warn-bg text-warn-ink' : 'bg-raised text-ink-2'}`}>{text}</span></div>
  )
  if (e.kind === 'tool_result' && e.name === 'match_delivery') {
    return chip(verifyCaption(e.result, e.next_action), e.next_action === 'PROCEED' ? 'positive' : e.next_action === 'BLOCK' ? 'negative' : 'warning')
  }
  if (e.kind === 'tool_result' && e.name === 'read_challan') return chip('Challan photo read', 'neutral')
  if (e.kind === 'commit') return e.ok ? null : chip(`Not saved (${e.code}): the supervisor said “${e.user_words ?? ''}”`, 'negative')
  if (e.kind === 'substep' && e.name === 'create_grn') return chip(`${e.detail} posted`, 'positive')
  if (e.kind === 'approval_requested') return chip('Sent to the PM for approval', 'warning')
  if (e.kind === 'human_decision') return chip(`${e.by} ${e.decision} GRN #${e.grn_no}${e.note ? ` · “${e.note}”` : ''}`, e.decision === 'approved' ? 'positive' : 'negative', true)
  if (e.kind === 'interrupted') return chip('Supervisor interrupted Munshi', 'neutral')
  if (e.kind === 'photo') return chip(`${e.photo_kind === 'truck' ? 'Truck plate' : 'Challan'} photo uploaded`, 'neutral')
  if (e.kind === 'session_start') return chip(`${e.user ?? 'Supervisor'} started a session`, 'neutral')
  return null
}
function TechRow({ e, args }: { e: BusEvent; args?: Record<string, any> }) {
  if (!['tool_result', 'substep', 'rule', 'commit', 'latency', 'interrupted', 'human_decision', 'error'].includes(e.kind)) return null
  const right = e.latency_ms != null ? fmtMs(e.latency_ms) : ''
  let text = ''
  if (e.kind === 'tool_result') text = `tool ${e.name}(${args ? Object.entries(args).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(', ') : ''}) → ${e.next_action ?? (e.ok === false ? 'error' : 'ok')}`
  if (e.kind === 'substep') text = `   ${e.ok ? 'ok' : '!!'} ${e.name} · ${e.detail}`
  if (e.kind === 'rule') text = `   rule ${e.type} · ${e.detail}`
  if (e.kind === 'commit') text = e.ok ? `commit ${e.draft_id}` : `commit refused: ${e.code} (user said “${e.user_words ?? ''}”)`
  if (e.kind === 'latency') text = 'latency: end of speech → first audio'
  if (e.kind === 'interrupted') text = 'barge-in: agent audio flushed'
  if (e.kind === 'human_decision') text = `human ${e.by} ${e.decision} GRN #${e.grn_no}`
  if (e.kind === 'error') text = `error ${e.code}: ${e.message}`
  return (
    <div className="flex gap-3 px-1 py-[2px] font-mono text-[12px] text-white/85">
      <span className="tabular w-16 shrink-0 text-white/40">{t(e.ts)}</span><span className="min-w-0 flex-1 break-words">{text}</span><span className="tabular text-white">{right}</span>
    </div>
  )
}

// ------------------------------------------------------------------ small widgets
/** A track at the true ratio, both ends labelled by the row's text. */
function Gauge({ label, value, max, right, tone }: { label: React.ReactNode; value: number; max: number; right: React.ReactNode; tone: string }) {
  const pct = Math.max(0, Math.min(100, (value / Math.max(max, 1)) * 100))
  return (
    <div className="py-2">
      <div className="mb-1.5 flex items-baseline justify-between gap-3 text-[14px]"><span className="min-w-0 truncate">{label}</span><span className="tabular shrink-0 text-muted">{right}</span></div>
      <div className="h-2 bg-raised"><div className={`h-full ${tone} transition-[width] duration-500`} style={{ width: `${pct}%` }} /></div>
    </div>
  )
}
function StatusChip({ g }: { g: any }) {
  if (g.status === 'reversed') return <Pill>Reversed</Pill>
  if (g.approval_status === 'pending') return <Pill tone="warning">PM pending</Pill>
  if (g.approval_status === 'approved') return <Pill tone="positive">Approved</Pill>
  if (g.approval_status === 'rejected') return <Pill tone="negative">Payment on hold</Pill>
  return <Pill tone="positive">Posted</Pill>
}
function Kpi({ label, value, sub, money }: { label: string; value: React.ReactNode; sub?: React.ReactNode; money?: boolean }) {
  return (
    <div className="min-w-0 px-5 py-4">
      <div className="text-[13px] text-muted">{label}</div>
      <div className={`tabular mt-1 text-[28px] leading-none tracking-[-0.01em] ${money ? 'font-bold' : 'font-medium'}`}>{value}</div>
      {sub && <div className="mt-1.5 truncate text-[13px] text-muted">{sub}</div>}
    </div>
  )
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
  const feedBox = useRef<HTMLDivElement>(null)
  const stick = useRef(true) // follow new events only while the reader is at the bottom of the feed
  const refreshT = useRef<number | undefined>(undefined)

  const refresh = useCallback(() => {
    clearTimeout(refreshT.current)
    refreshT.current = window.setTimeout(async () => {
      try {
        const [s, a] = await Promise.all([api(`/api/console/state?site=${site}`), api<any[]>(`/api/audit?site=${site}&limit=14`)])
        setState(s); setAudit(a)
      } catch { /* keep the last good state; the next event retries */ }
    }, 250)
  }, [site])
  useEffect(() => { refresh() }, [refresh])
  const [evalSum, setEvalSum] = useState<EvalSummary | null>(null)
  useEffect(() => { api<EvalSummary>('/api/eval/summary').then(setEvalSum).catch(() => {}) }, [])

  const live = useEvents((e) => {
    if (e.kind === 'tool_call') { args.current.set(e.id, e.args); return }
    if (e.kind === 'demo_reset') { setEvents([]); setFlow({ step: -1, tone: 'idle', caption: '' }); refresh(); return }
    if (e.site && e.site !== site) return
    setFlow((f) => reduceFlow(f, e))
    if (['ledger_changed', 'human_decision', 'commit', 'latency', 'approval_requested'].includes(e.kind)) refresh()
    setEvents((l) => [...l, e].slice(-300))
  })
  // scroll the feed box itself (scrollIntoView also scrolled the page away from the GRN and audit tables)
  useEffect(() => { const el = feedBox.current; if (el && stick.current) el.scrollTop = el.scrollHeight }, [events, tech])
  useEffect(() => () => { noise.current.stop(); meterStop.current?.(); meterStop.current = null }, []) // leave the page: stop the mic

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

  const siteLabel = site === 'MAA-C' ? 'Chennai · Tower C' : 'Pune · Tower B'
  const lastGrn = (state?.grns ?? [])[0]

  return (
    <div className="min-h-full bg-ground">
      <header className="sticky top-0 z-20 border-b border-border bg-ground">
        <div className="mx-auto flex h-14 max-w-[1400px] items-center gap-4 px-6">
          <Wordmark sub="Ops console" />
          {isAdmin && (
            <div className="ml-4 flex rounded-[4px] bg-raised p-1" role="tablist" aria-label="Site">
              {[['PNQ-B', 'Pune · Tower B'], ['MAA-C', 'Chennai · Tower C']].map(([code, label]) => (
                <button key={code} role="tab" aria-selected={site === code} onClick={() => setParams({ site: code })} className={`press h-8 rounded-[3px] px-3 text-[13px] font-semibold ${site === code ? 'bg-surface text-ink' : 'text-muted hover:text-ink'}`}>{label}</button>
              ))}
            </div>
          )}
          <div className="ml-auto flex items-center gap-4 text-[13px]">
            <span className="flex items-center gap-1.5 font-semibold"><span className={`h-2 w-2 rounded-full ${live ? 'blink bg-signal' : 'bg-negative'}`} />{live ? 'Live feed' : 'Feed offline, retrying'}</span>
            <Button size="sm" icon="sliders" onClick={() => setDrawer(true)}>Demo tools{noiseOn ? ' · noise on' : ''}</Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1400px] space-y-3 px-6 pb-10 pt-6">
        {/* grid: 3fr | 2fr columns, 12px gutter, used by every row below */}
        <div className="flex items-end justify-between gap-6 pb-2">
          <div>
            <h1 className="text-[26px] font-semibold leading-tight tracking-[-0.02em]">{siteLabel}</h1>
            <p className="mt-1 text-[15px] text-muted">
              {k.pending_approvals ? <><b className="font-semibold text-ink">{k.pending_approvals} waiting for the PM</b> · </> : ''}
              {lastGrn ? <>Last receipt GRN #{lastGrn.grn_no}, {lastGrn.vendor.split(' ')[0]}, {lastGrn.lines.map((l: any) => `${l.qty} ${l.uom} ${l.item}`).join(' + ')}</> : 'No receipts yet today'}
            </p>
          </div>
          <a href="/pm" className="press hidden items-center gap-1.5 rounded-[3px] px-3 py-2 text-[14px] font-semibold hover:bg-raised md:inline-flex">Open approvals <Icon name="chevron" size={16} /></a>
        </div>

        <section className="grid grid-cols-2 divide-x divide-y divide-border bg-surface lg:grid-cols-4 lg:divide-y-0" aria-label="Today">
          <Kpi label="Deliveries today" value={k.entries_today ?? 0} sub={`${inr(k.value_today_inr)} received`} />
          <Kpi label="Waiting for the PM" value={<span className={k.pending_approvals ? 'text-warning' : ''}>{k.pending_approvals ?? 0}</span>} sub={k.pending_approvals ? 'exceptions to decide' : 'nothing waiting'} />
          <Kpi label="Exceptions caught, last 30 days" value={k.exceptions_30d ?? 0} sub={`${inr(k.value_flagged_30d_inr)} at risk, decided`} />
          <Kpi label="Response time, median" value={k.latency_p50_ms == null ? <span className="text-[18px] text-muted">No turns yet</span> : fmtMs(k.latency_p50_ms)} sub={k.latency_n ? `p95 ${fmtMs(k.latency_p95_ms)} · ${k.latency_n} turns` + (k.latency_split?.model?.n ? ` · waiting for end of speech ${fmtMs(k.latency_split.vad_wait.p50)}, tools ${fmtMs(k.latency_split.tool.p50)}, model ${fmtMs(k.latency_split.model.p50)}` : ' · includes a 1 s pause') : 'appears after the first voice entry'} />
        </section>

        {evalSum && <EvalBand s={evalSum} />}

        <FlowGraphic f={flow} />

        <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <section className="flex h-[560px] flex-col overflow-hidden bg-surface">
            <div className="flex items-center justify-between border-b border-rule px-5 py-3">
              <h2 className="text-[16px] font-semibold">{tech ? 'Technical log' : 'Conversation'}</h2>
              <div className="flex rounded-[4px] bg-raised p-0.5 text-[13px]" role="tablist" aria-label="View">
                {[[false, 'Story'], [true, 'Tool calls and latency']].map(([v, l]) => (
                  <button key={String(v)} role="tab" aria-selected={tech === v} onClick={() => setTech(v as boolean)} className={`press h-7 rounded-[3px] px-3 font-semibold ${tech === v ? 'bg-surface text-ink' : 'text-muted hover:text-ink'}`}>{l as string}</button>
                ))}
              </div>
            </div>
            <div ref={feedBox} onScroll={(e) => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120 }}
              className={`min-h-0 flex-1 space-y-1.5 overflow-y-auto p-4 ${tech ? 'bg-ink' : ''}`}>
              {story.length === 0 && (
                <div className={`mx-auto mt-20 max-w-sm text-center text-[15px] ${tech ? 'text-white/70' : 'text-muted'}`}>
                  <Icon name="mic" size={28} className="mx-auto mb-2" />Open <b className={tech ? 'text-white' : 'text-ink'}>/site</b> on a phone and start talking. Every turn, check and decision appears here as it happens.
                </div>
              )}
              {tech ? story.map((e) => <TechRow key={e.id} e={e} args={e.call_id ? args.current.get(e.call_id) : undefined} />)
                : story.map((e) => <StoryItem key={e.id} e={e} />)}
            </div>
          </section>

          <aside className="flex h-[560px] flex-col gap-3">
            <section className="max-h-[50%] flex-none overflow-y-auto bg-surface px-5 py-4">
              <div className="flex items-baseline justify-between"><h2 className="text-[16px] font-semibold">Trucks due today</h2><span className="text-[13px] text-muted">received of due, by PO</span></div>
              {(state?.plan ?? []).length === 0 && <p className="mt-3 text-[14px] text-muted">Nothing scheduled today.</p>}
              <div className="mt-1">
                {(state?.plan ?? []).map((p: any) => (
                  <Gauge key={p.po_no + p.item} label={<><b className="font-semibold">{p.vendor.split(' ')[0]}</b> · {p.item}</>} value={p.received} max={p.due}
                    right={<>{p.received} of {p.due} {p.uom}{p.status === 'fulfilled' ? (p.received < p.due ? <span className="ml-1 font-semibold text-warning">short</span> : <span className="ml-1 text-positive">done</span>) : <span className="ml-1">awaited</span>}</>}
                    tone={p.status === 'fulfilled' ? (p.received < p.due ? 'bg-amber' : 'bg-ink') : 'bg-steel/50'} />
                ))}
              </div>
            </section>
            <section className="min-h-0 flex-1 overflow-y-auto bg-surface px-5 py-4">
              <div className="flex items-baseline justify-between"><h2 className="text-[16px] font-semibold">Stock</h2><span className="text-[13px] text-muted">days of use left, of 14</span></div>
              <div className="mt-1">
                {(state?.stock ?? []).map((s: any) => (
                  <Gauge key={s.item} label={s.item} value={s.days_left ?? 0} max={14}
                    right={<>{Number(s.stock).toLocaleString('en-IN')} {s.uom} · <span className={s.days_left < 4 ? 'font-semibold text-negative' : s.days_left < 7 ? 'font-semibold text-warning' : ''}>{s.days_left ?? '—'} d</span></>}
                    tone={s.days_left < 4 ? 'bg-negative' : s.days_left < 7 ? 'bg-amber' : 'bg-ink'} />
                ))}
              </div>
            </section>
          </aside>
        </div>

        <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <section className="bg-surface px-5 py-4">
            <div className="flex items-baseline justify-between"><h2 className="text-[16px] font-semibold">Goods receipts</h2><span className="text-[13px] text-muted">latest {Math.min(8, (state?.grns ?? []).length)}</span></div>
            <table className="mt-2 w-full text-[14px]">
              <thead><tr className="text-left text-[12px] text-muted">
                <th className="py-2 pr-3 font-normal">GRN</th><th className="py-2 pr-3 font-normal">Vendor and items</th><th className="py-2 pr-3 font-normal">Challan</th><th className="py-2 pr-3 text-right font-normal">Value</th><th className="py-2 text-right font-normal">Status</th>
              </tr></thead>
              <tbody>
                {(state?.grns ?? []).length === 0 && <tr><td colSpan={5} className="py-4 text-muted">No receipts yet.</td></tr>}
                {(state?.grns ?? []).slice(0, 8).map((g: any) => (
                  <tr key={g.grn_id} className={`border-t border-rule ${g.status === 'reversed' ? 'text-muted line-through decoration-steel/60' : ''}`}>
                    <td className="tabular py-2.5 pr-3 font-semibold">#{g.grn_no}</td>
                    <td className="max-w-0 py-2.5 pr-3"><div className="truncate"><b className="font-semibold">{g.vendor.split(' ')[0]}</b> · {g.lines.map((l: any) => `${l.qty} ${l.uom} ${l.item}`).join(' + ')}</div><div className="truncate text-[12px] text-muted">by {g.created_by.split(' ')[0]}</div></td>
                    <td className="tabular py-2.5 pr-3 text-ink-2">{g.challan_no}</td>
                    <td className="tabular py-2.5 pr-3 text-right">{inr(g.value_inr)}</td>
                    <td className="py-2.5 text-right"><StatusChip g={g} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          <section className="bg-surface px-5 py-4">
            <div className="flex items-baseline justify-between"><h2 className="text-[16px] font-semibold">Audit trail</h2><span className="text-[13px] text-muted">who did what</span></div>
            <ul className="mt-2">
              {audit.length === 0 && <li className="py-3 text-[14px] text-muted">Nothing recorded yet.</li>}
              {audit.map((a) => {
                const ic = a.action.includes('approved') ? 'check' : a.action.includes('rejected') ? 'x' : a.action.includes('reversed') ? 'undo' : a.action.includes('duplicate') ? 'alert' : a.action.includes('approval_requested') ? 'send' : a.action.includes('attendance') ? 'user' : 'box'
                return (
                  <li key={a.id} className="flex gap-2.5 border-t border-rule py-2 text-[13px] first:border-0">
                    <Icon name={ic as any} size={15} className="mt-0.5 text-muted" />
                    <span className="min-w-0 flex-1"><b className="font-semibold">{a.actor}</b> · {a.summary}</span>
                    <span className="tabular shrink-0 text-[12px] text-muted">{new Date(a.at).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}</span>
                  </li>
                )
              })}
            </ul>
          </section>
        </div>
      </main>

      {drawer && (
        <div className="fixed inset-0 z-40 flex justify-end bg-ink/30" onClick={() => setDrawer(false)}>
          <div role="dialog" aria-modal="true" aria-label="Demo tools" className="h-full w-[380px] space-y-3 overflow-y-auto bg-ground p-5 shadow-[-12px_0_40px_rgba(0,0,0,.18)]" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between"><h2 className="text-[18px] font-semibold">Demo tools</h2>
              <button className="press grid h-9 w-9 place-items-center rounded-[3px] hover:bg-raised" onClick={() => setDrawer(false)} aria-label="Close"><Icon name="x" size={18} /></button></div>
            <section className="overflow-hidden bg-ink text-white">
              <div className="hazard h-1.5" aria-hidden="true" />
              <div className="p-4">
                <div className="flex items-center justify-between"><span className="flex items-center gap-2 font-semibold"><Icon name="volume" size={18} />Site noise</span>
                  <button onClick={toggleNoise} className={`press h-8 rounded-[3px] px-3 text-[13px] font-semibold ${noiseOn ? 'bg-white text-ink' : 'bg-signal text-white'}`}>{noiseOn ? 'Stop' : 'Play'}</button></div>
                <label className="mt-3 block text-[12px] text-white/70">Volume
                  <input type="range" min={0} max={1} step={0.05} value={noiseLevel} className="mt-1 w-full accent-[#c62f2f]"
                    onChange={(e) => { const v = +e.target.value; setNoiseLevel(v); noise.current.setLevel(v) }} /></label>
                <div className="mt-2 flex items-end gap-2"><div className="tabular text-[36px] font-semibold leading-none">{dbShown ?? '—'}</div><div className="pb-1 text-[12px] text-white/65">dB at the mic (relative)</div></div>
                <div className="mt-2 h-2 bg-white/10"><div className="h-2 bg-signal" style={{ width: `${Math.max(0, Math.min(100, ((dbShown ?? 0) - 30) * 1.6))}%` }} /></div>
                <p className="mt-2 text-[12px] text-white/65">Mixer rumble, jackhammer, grinder and a reversing beeper through the speakers.</p>
              </div>
            </section>
            <section className="bg-surface p-4 text-[14px]">
              <h3 className="font-semibold">Reset demo data</h3>
              <p className="mt-1 text-[13px] text-muted">Restores 30 days of history; the next GRN is #1027; today’s trucks reopen.</p>
              <div className="mt-3 flex gap-2">
                <input value={pin} onChange={(e) => setPin(e.target.value)} placeholder="PIN" aria-label="Demo PIN" type="password" className="h-10 w-28 rounded-[3px] border border-control px-3 outline-none focus:border-ink" />
                <Button variant="primary" size="md" icon="refresh" className="flex-1" disabled={!pin} onClick={reset}>Reset</Button>
              </div>
            </section>
          </div>
        </div>
      )}
    </div>
  )
}


type Stat = { value: number; k: number; n: number; ci: [number, number] | null }
type EvalSummary = {
  noise_db: string; runs_n: number; false_commits: number; real_false_commits: number | null
  posted_number_acc: Stat | null; first_pass_number_acc: Stat | null; completion_voice_only: Stat | null
  real_first_pass_number_acc: Stat | null; real_posted_number_acc: Stat | null; model_ms_p50: number | null
}

/** Headline of the noisy-speech evaluation, exactly as eval/report.py wrote it (docs/eval-report.md). */
function EvalBand({ s }: { s: EvalSummary }) {
  const pct = (x: Stat | null) => (x ? `${(100 * x.value).toFixed(1)}%` : '—')
  const ci = (x: Stat | null) => (x?.ci ? `95% CI ${(100 * x.ci[0]).toFixed(1)}–${(100 * x.ci[1]).toFixed(1)}` : '')
  const items: [string, string, string][] = [
    ['Posted entries with the right numbers', pct(s.posted_number_acc),
      `${s.posted_number_acc?.k ?? 0} of ${s.posted_number_acc?.n ?? 0} in ${s.noise_db} dB site noise · ${ci(s.posted_number_acc)}`],
    ['Numbers right on the first try', pct(s.first_pass_number_acc), `before any read-back · ${ci(s.first_pass_number_acc)}`],
    ['Real voices, first try', pct(s.real_first_pass_number_acc),
      `consented speakers, own phones · ${ci(s.real_first_pass_number_acc)}`],
    ['Wrong entries posted', String(s.false_commits), `in ${s.runs_n} noisy test runs` +
      (s.real_false_commits ? ` · ${s.real_false_commits} in the real-voice pilot, fixed since` : '')],
  ]
  return (
    <section className="bg-surface" aria-label="Measured accuracy">
      <div className="flex items-baseline justify-between px-5 pt-3">
        <h2 className="text-[13px] font-semibold uppercase tracking-[0.08em] text-ink-2">Measured accuracy · noisy-speech evaluation</h2>
        <span className="text-[12px] text-muted">from docs/eval-report.md, streamed through this pipeline</span>
      </div>
      <div className="grid grid-cols-2 divide-x divide-border lg:grid-cols-4">
        {items.map(([label, value, sub]) => (
          <div key={label} className="px-5 py-3">
            <div className="text-[13px] text-ink-2">{label}</div>
            <div className="text-[26px] font-semibold leading-tight">{value}</div>
            <div className="text-[12px] text-muted">{sub}</div>
          </div>
        ))}
      </div>
    </section>
  )
}
