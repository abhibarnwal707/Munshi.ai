import { useCallback, useEffect, useRef, useState } from 'react'
import { getSession, logout } from '../lib/auth'
import { api, useEvents, type BusEvent } from '../lib/api'
import { feedback } from '../lib/feedback'
import { DailyReport } from '../components/DailyReport'
import { enablePush, pushState, type PushState } from '../lib/push'
import { Button, Icon, Notice, Pill, Wordmark, inr, type IconName } from '../components/ui'

type Ap = Record<string, any>
const REASON: Record<string, { label: string }> = {
  SHORTAGE: { label: 'Short supply' }, OVER_RATE: { label: 'Rate above contract' },
  TRUCK_MISMATCH: { label: 'Truck mismatch' }, SUSPECTED_DUPLICATE: { label: 'Possible double billing' },
}
const when = (iso?: string | null) => (iso ? new Date(iso).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—')

export default function PM() {
  const me = getSession()!.user
  const [tab, setTab] = useState<'pending' | 'history' | 'ask' | 'report'>('pending')
  const [invite, setInvite] = useState<string | null>(null)
  async function makeInvite() {
    try { setInvite((await api<{ code: string }>('/api/invites', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ uses: 1, days: 7 }) })).code) }
    catch (e) { setInvite(`error: ${(e as Error).message}`) }
  }
  const [q, setQ] = useState('')
  const [chat, setChat] = useState<{ q: string; a?: any; err?: string }[]>([])
  const [asking, setAsking] = useState(false)
  const [items, setItems] = useState<Ap[]>([])
  const [alerts, setAlerts] = useState<PushState>('off')
  const focusId = Number(new URLSearchParams(location.search).get('approval')) || null // deep link from a push
  useEffect(() => { pushState().then(setAlerts).catch(() => setAlerts('unsupported')) }, [])
  useEffect(() => { if (focusId) setTimeout(() => document.getElementById(`ap-${focusId}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 600) }, [focusId, items.length])
  const [notes, setNotes] = useState<Record<number, string>>({})
  const [busy, setBusy] = useState<number | null>(null)
  const [zoom, setZoom] = useState<string | null>(null)
  const first = useRef(true)

  const load = useCallback(async () => {
    setItems(await api<Ap[]>(`/api/approvals?site=${me.site ?? 'PNQ-B'}&status=all&limit=60`))
  }, [me.site])
  useEffect(() => { load(); if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission() }, [load])
  useEvents((e: BusEvent) => {
    if (e.kind === 'approval_requested' && !first.current) {
      feedback('pending')
      if ('Notification' in window && Notification.permission === 'granted' && document.hidden)
        new Notification('AI Munshi: approval needed', { body: `New exception at ${e.site}`, tag: `g${e.grn_id}` })
    }
    if (['approval_requested', 'human_decision', 'ledger_changed', 'demo_reset'].includes(e.kind)) load()
  }, 0)
  useEffect(() => { const t = setTimeout(() => (first.current = false), 1500); return () => clearTimeout(t) }, [])


  async function decide(a: Ap, decision: 'approved' | 'rejected') {
    setBusy(a.approval_id)
    try {
      await api(`/api/approvals/${a.approval_id}`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision, note: notes[a.approval_id] || null }) })  // decider = logged-in PM (server-side)
      feedback(decision === 'approved' ? 'posted' : 'blocked')
      await load()
    } finally { setBusy(null) }
  }

  const pending = items.filter((a) => a.approval.status === 'pending')
  const decided = items.filter((a) => a.approval.status !== 'pending')
  const approvedN = decided.filter((a) => a.approval.status === 'approved').length

  const atRisk = pending.reduce((n, a) => n + (a.approval.value_at_risk_inr ?? 0), 0)
  const siteLabel = me.site === 'MAA-C' ? 'Chennai · Tower C' : 'Pune · Tower B'
  const TABS: { key: typeof tab; label: string; icon: IconName; count?: number }[] = [
    { key: 'pending', label: 'To decide', icon: 'inbox', count: pending.length }, { key: 'history', label: 'History', icon: 'history' },
    { key: 'ask', label: 'Ask', icon: 'sparkle' }, { key: 'report', label: 'Report', icon: 'report' },
  ]

  return (
    <div className="mx-auto min-h-full max-w-md bg-ground pb-[calc(76px+env(safe-area-inset-bottom))]">
      <header className="sticky top-0 z-10 bg-surface px-4 pb-3 pt-[max(0.75rem,env(safe-area-inset-top))]">
        <div className="flex items-center justify-between">
          <Wordmark />
          <div className="flex items-center gap-1">
            <button className="press flex h-9 items-center gap-1.5 rounded-[3px] px-2.5 text-[13px] font-semibold hover:bg-raised" onClick={makeInvite}><Icon name="plus" size={16} />Invite supervisor</button>
            <button className="press grid h-9 w-9 place-items-center rounded-[3px] text-muted hover:bg-raised" onClick={logout} aria-label="Log out" title="Log out"><Icon name="logout" size={18} /></button>
          </div>
        </div>
        <h1 className="mt-3 text-[19px] font-semibold leading-tight tracking-[-0.01em]">{siteLabel}</h1>
        <p className="mt-0.5 text-[14px] text-muted">
          {pending.length ? <><b className="font-semibold text-ink">{pending.length} decision{pending.length > 1 ? 's' : ''} waiting</b>{atRisk > 0 && <> · <b className="tabular font-semibold text-ink">{inr(atRisk)}</b> at risk</>}</> : 'Nothing waiting for you'} · {me.name}
        </p>
      </header>
      <div className="hazard h-1.5" aria-hidden="true" />

      {(invite || (alerts !== 'on' && alerts !== 'unsupported')) && (
        <div className="space-y-2 px-3 pt-3">
          {alerts !== 'on' && alerts !== 'unsupported' && (
            <Notice tone={alerts === 'denied' || alerts === 'server_off' ? 'neutral' : 'warning'} icon="bell"
              action={alerts === 'off' ? <Button size="sm" variant="primary" onClick={async () => { try { setAlerts(await enablePush()) } catch { setAlerts('off') } }}>Turn on</Button> : undefined}>
              {alerts === 'denied' ? 'Alerts are blocked in this browser’s settings.' : alerts === 'server_off' ? 'Alerts are not set up on the server.' : 'Get a buzz when a new approval arrives, even with the app closed.'}
            </Notice>
          )}
          {invite && (
            <Notice icon="user" action={<button onClick={() => setInvite(null)} aria-label="Dismiss"><Icon name="x" size={16} /></button>}>
              {invite.startsWith('error') ? invite : <>Invite code, 1 use, valid 7 days: <b className="font-mono text-[15px] tracking-[0.15em]">{invite}</b></>}
            </Notice>
          )}
        </div>
      )}

      {tab === 'pending' && (
        <div className="space-y-3 p-3">
          {pending.length === 0 && (
            <div className="cut-br bg-surface p-6">
              <Icon name="check" size={28} className="text-positive" />
              <p className="mt-2 text-[17px] font-semibold">All clear</p>
              <p className="mt-1 text-[14px] text-muted">New shortages, over-rate bills and truck mismatches will appear here as soon as a supervisor logs them.</p>
            </div>
          )}
          {pending.map((a) => (
            <article key={a.approval_id} id={`ap-${a.approval_id}`} className={`slide-in cut-br overflow-hidden bg-surface ${focusId === a.approval_id ? 'outline outline-2 outline-signal' : ''}`}>
              <div className="h-1.5 bg-warning" aria-hidden="true" />
              <div className="p-4">
                <div className="flex items-start justify-between gap-3">
                  <h2 className="text-[17px] font-semibold leading-snug">{a.approval.reasons.map((r: string) => REASON[r]?.label ?? r).join(' · ')}</h2>
                  <div className="shrink-0 text-right">
                    <div className="tabular text-[20px] font-bold leading-none">{inr(a.approval.value_at_risk_inr)}</div>
                    <div className="mt-0.5 text-xs text-muted">at risk</div>
                  </div>
                </div>
                <p className="mt-2 text-[15px] leading-snug text-ink-2">{a.approval.summary}</p>

                <div className="mt-3 grid grid-cols-[1fr_auto] gap-3">
                  <dl className="space-y-1.5 text-[14px]">
                    {a.lines.map((l: any) => (
                      <div key={l.line_no}><b className="tabular font-semibold">{l.qty} {l.uom}</b> {l.item}{l.po_expected_today != null && <span className="text-muted"> · PO {l.po_expected_today}</span>}</div>
                    ))}
                    <div className="text-muted">GRN #{a.grn_no} · {a.vendor} · challan <span className="tabular">{a.challan_no}</span>{a.truck_no ? ` · ${a.truck_no}` : ''}</div>
                    <div className="text-muted">Vendor reliability <b className="font-semibold text-ink">{Math.round(a.vendor_reliability * 100)}%</b>{a.vendor_issues_30d > 0 && <> · <b className="font-semibold text-ink">{a.vendor_issues_30d}</b> issues in 30 days</>}</div>
                  </dl>
                  {a.photo_id ? (
                    <button onClick={() => setZoom(a.photo_id)} className="press relative h-28 w-24 overflow-hidden rounded-[3px] bg-raised" aria-label="Open challan photo">
                      <img src={`/api/photos/${a.photo_id}`} alt="Challan photo" className="h-full w-full object-cover" />
                      <span className="absolute inset-x-0 bottom-0 bg-ink/75 py-0.5 text-center text-[11px] font-medium text-white">Challan</span>
                    </button>
                  ) : <div className="grid h-28 w-24 place-items-center rounded-[3px] bg-raised px-2 text-center text-[12px] text-muted">No photo · voice only</div>}
                </div>

                <div className="mt-3 rounded-[3px] bg-ground px-3 py-2.5 text-[13px]">
                  <div className="text-muted">Logged by <b className="font-semibold text-ink">{a.approval.requested_by}</b> · {when(a.posted_at)}{a.evidence?.geo?.lat && <span className="ml-1 inline-flex items-center gap-0.5"><Icon name="pin" size={13} />on site</span>}</div>
                  <div className="mt-0.5 text-ink-2">Confirmed with: “{a.evidence?.confirm_transcript ?? (a.evidence?.tapped ? 'tapped Yes' : '—')}”</div>
                </div>

                <label className="mt-3 block">
                  <span className="mb-1 block text-[13px] font-medium">Note for the record <span className="font-normal text-muted">(optional)</span></span>
                  <input className="h-11 w-full rounded-[3px] border border-control px-3 text-[15px] outline-none focus:border-ink" placeholder="e.g. raise a debit note"
                    value={notes[a.approval_id] ?? ''} onChange={(e) => setNotes({ ...notes, [a.approval_id]: e.target.value })} />
                </label>
                <div className="mt-3 grid grid-cols-2 gap-2">
                  <button disabled={busy === a.approval_id} onClick={() => decide(a, 'approved')} className="press flex h-14 items-center justify-center gap-2 rounded-[3px] bg-positive text-[16px] font-semibold text-white disabled:opacity-50"><Icon name="check" size={20} stroke={2.25} />Approve</button>
                  <button disabled={busy === a.approval_id} onClick={() => decide(a, 'rejected')} className="press flex h-14 items-center justify-center gap-2 rounded-[3px] border border-control bg-surface text-[16px] font-semibold text-negative hover:border-negative disabled:opacity-50"><Icon name="x" size={20} stroke={2.25} />Reject</button>
                </div>
                <p className="mt-2 text-[13px] text-muted">Reject keeps the goods but puts the vendor’s payment on hold.</p>
                <a className="press mt-2 inline-flex items-center gap-1.5 text-[14px] font-semibold text-ink underline-offset-2 hover:underline" target="_blank" rel="noreferrer"
                  href={`https://wa.me/?text=${encodeURIComponent(`AI Munshi · GRN ${a.grn_no} · ${a.vendor} · challan ${a.challan_no} · ${a.approval.reasons.join(', ')}${a.approval.value_at_risk_inr ? ` · Rs ${a.approval.value_at_risk_inr} at risk` : ''} · ${location.origin}/pm?approval=${a.approval_id}`)}`}><Icon name="share" size={16} />Share on WhatsApp</a>
              </div>
            </article>
          ))}
        </div>
      )}

      {tab === 'history' && (
        <div className="p-3">
          <div className="flex items-baseline justify-between px-1 pb-2 text-[14px]">
            <span><b className="font-semibold">{decided.length}</b> decisions</span>
            <span className="text-muted"><span className="tabular">{approvedN}</span> approved · <span className="tabular">{decided.length - approvedN}</span> rejected</span>
          </div>
          <div className="divide-y divide-rule bg-surface">
            {decided.length === 0 && <div className="p-5 text-[14px] text-muted">No decisions yet.</div>}
            {decided.map((a) => (
              <div key={a.approval_id} className="px-4 py-3 text-[14px]">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold">GRN #{a.grn_no} · {a.vendor.split(' ')[0]}</span>
                  <Pill tone={a.approval.status === 'approved' ? 'positive' : 'negative'}>{a.approval.status === 'approved' ? 'Approved' : 'Rejected'}{a.payment_hold ? ' · payment on hold' : ''}</Pill>
                </div>
                <div className="mt-0.5 text-muted">{a.approval.reasons.map((r: string) => REASON[r]?.label ?? r).join(', ')} · <span className="tabular">{inr(a.approval.value_at_risk_inr)}</span></div>
                <div className="mt-1 text-ink-2"><b className="font-semibold">{a.approval.decided_by}</b> · {when(a.approval.decided_at)}{a.approval.note && <> · “{a.approval.note}”</>}</div>
                <div className="text-[13px] text-muted">Requested by {a.approval.requested_by} · {when(a.approval.requested_at)}</div>
              </div>
            ))}
          </div>
        </div>
      )}
      {tab === 'report' && <DailyReport />}
      {tab === 'ask' && (
        <div className="space-y-3 p-3">
          <div className="cut-br bg-surface p-4">
            <h2 className="text-[17px] font-semibold">Ask about your site</h2>
            <p className="mt-1 text-[14px] text-muted">Answers come from governed, de-identified BigQuery data through a read-only analyst that can only see <b className="font-semibold text-ink">{me.site === 'MAA-C' ? 'Chennai' : 'Pune'}</b>.</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {['Which vendor short-supplied most in the last 30 days?', 'Kaun sa material sabse jaldi khatam hoga?',
                'Is mahine kitne approvals reject hue?', 'How much cement did we receive this week?'].map((ex) => (
                <button key={ex} onClick={() => setQ(ex)} className="press rounded-[3px] border border-control bg-surface px-3 py-1.5 text-left text-[13px] hover:border-ink">{ex}</button>
              ))}
            </div>
          </div>
          {chat.map((c, i) => (
            <div key={i} className="space-y-2">
              <div className="ml-auto max-w-[85%] rounded-[14px] rounded-br-[3px] bg-surface px-4 py-2.5 text-[15px]">{c.q}</div>
              {c.a && (
                <div className="max-w-[92%] rounded-[14px] rounded-bl-[3px] bg-ink px-4 py-3 text-[15px] text-white">
                  <div>{c.a.answer}</div>
                  <div className="mt-2 text-[12px] text-white/55">
                    <span className="tabular">{(c.a.latency_ms / 1000).toFixed(1)} s · {c.a.tokens_in + c.a.tokens_out} tokens · {c.a.sql.length} quer{c.a.sql.length === 1 ? 'y' : 'ies'}</span>
                    {c.a.sql.length > 0 && <details className="mt-1"><summary className="cursor-pointer">Show the SQL</summary><pre className="mt-1 whitespace-pre-wrap text-[11px] text-white/75">{c.a.sql.join('\n\n')}</pre></details>}
                  </div>
                </div>
              )}
              {c.err && <div className="rounded-[3px] bg-neg-bg px-3 py-2 text-sm text-neg-ink">{c.err}</div>}
              {!c.a && !c.err && <div className="blink text-sm text-muted">Checking the data…</div>}
            </div>
          ))}
          <form className="sticky bottom-[calc(84px+env(safe-area-inset-bottom))] flex gap-2" onSubmit={async (e) => {
            e.preventDefault(); if (!q.trim() || asking) return
            const question = q.trim(); setQ(''); setAsking(true)
            setChat((c) => [...c, { q: question }])
            try {
              const a = await api('/api/ask', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question }) })
              setChat((c) => c.map((x, j) => (j === c.length - 1 ? { ...x, a } : x)))
            } catch (ex) {
              setChat((c) => c.map((x, j) => (j === c.length - 1 ? { ...x, err: (ex as Error).message } : x)))
            } finally { setAsking(false) }
          }}>
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask in Hindi or English…" aria-label="Your question" className="h-12 flex-1 rounded-[3px] border border-control bg-surface px-4 text-[15px] outline-none focus:border-ink" />
            <Button variant="primary" size="lg" icon="send" disabled={asking || !q.trim()}>Ask</Button>
          </form>
        </div>
      )}

      {/* bottom tab bar: four destinations, labelled */}
      <nav className="fixed inset-x-0 bottom-0 z-20 mx-auto grid max-w-md grid-cols-4 border-t border-border bg-surface pb-[env(safe-area-inset-bottom)]" aria-label="Sections">
        {TABS.map((tb) => (
          <button key={tb.key} onClick={() => setTab(tb.key)} aria-current={tab === tb.key ? 'page' : undefined}
            className={`press relative flex h-[68px] flex-col items-center justify-center gap-1 text-[12px] font-semibold ${tab === tb.key ? 'text-ink' : 'text-muted'}`}>
            {tab === tb.key && <span className="absolute inset-x-6 top-0 h-[3px] bg-signal" />}
            <span className="relative"><Icon name={tb.icon} size={22} />
              {!!tb.count && <span className="tabular absolute -right-2.5 -top-1.5 grid h-[18px] min-w-[18px] place-items-center rounded-full bg-signal px-1 text-[11px] font-bold text-white">{tb.count}</span>}
            </span>
            {tb.label}
          </button>
        ))}
      </nav>
      {zoom && <div className="fixed inset-0 z-50 grid place-items-center bg-black/90 p-2" onClick={() => setZoom(null)} role="dialog" aria-label="Challan photo"><img src={`/api/photos/${zoom}`} alt="Challan photo, full size" className="max-h-full max-w-full" /><button className="absolute right-3 top-[max(0.75rem,env(safe-area-inset-top))] grid h-11 w-11 place-items-center rounded-[3px] bg-white/10 text-white" aria-label="Close"><Icon name="x" size={22} /></button></div>}
    </div>
  )
}
