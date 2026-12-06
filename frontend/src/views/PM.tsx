import { useCallback, useEffect, useRef, useState } from 'react'
import { getSession, logout } from '../lib/auth'
import { api, useEvents, type BusEvent } from '../lib/api'
import { feedback } from '../lib/feedback'
import { DailyReport } from '../components/DailyReport'
import { enablePush, pushState, type PushState } from '../lib/push'

type Ap = Record<string, any>
const REASON: Record<string, { label: string; icon: string }> = {
  SHORTAGE: { label: 'Short supply', icon: '📉' }, OVER_RATE: { label: 'Rate above contract', icon: '💸' },
  TRUCK_MISMATCH: { label: 'Truck mismatch', icon: '🚚' }, SUSPECTED_DUPLICATE: { label: 'Possible double billing', icon: '♊' },
}
const inr = (v?: number | null) => (v == null ? '—' : `₹${Math.round(v).toLocaleString('en-IN')}`)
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

  return (
    <div className="mx-auto min-h-full max-w-md bg-paper pb-10">
      <header className="sticky top-0 z-10 bg-ink px-4 pb-0 pt-4 text-white">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-saffron">AI Munshi · Approvals</div>
            <div className="text-lg font-bold">{me.name}</div>
          </div>
          <div className="flex items-center gap-3">
            {alerts !== 'on' && alerts !== 'unsupported' && (
              <button className="rounded-lg bg-saffron px-2 py-1 text-xs font-bold text-ink" title="Get approval alerts with the app closed"
                onClick={async () => { try { setAlerts(await enablePush()) } catch { setAlerts('off') } }}>
                {alerts === 'denied' ? '🔕 Alerts blocked' : alerts === 'server_off' ? '🔕 Alerts not set up' : '🔔 Enable alerts'}
              </button>
            )}
            <button className="rounded-lg bg-white/10 px-2 py-1 text-xs font-semibold" onClick={makeInvite}>+ Invite supervisor</button>
            <button className="text-xs text-white/70" onClick={logout}>log out</button>
          </div>
        </div>
        {invite && <div className="mt-2 rounded-lg bg-white/10 px-3 py-2 text-sm">Invite code (1 use, 7 days): <b className="font-mono tracking-widest">{invite}</b> <button className="ml-2 text-xs text-white/60" onClick={() => setInvite(null)}>✕</button></div>}
        <div className="mt-3 flex">
          {(['pending', 'history', 'ask', 'report'] as const).map((t) => (
            <button key={t} onClick={() => setTab(t)}
              className={`flex-1 border-b-4 pb-2 text-sm font-bold ${tab === t ? 'border-saffron text-white' : 'border-transparent text-white/50'}`}>
              {t === 'pending' ? `Pending (${pending.length})` : t === 'history' ? `History (${decided.length})` : t === 'ask' ? '✨ Ask' : '📋 Report'}
            </button>
          ))}
        </div>
      </header>

      {tab === 'pending' && (
        <div className="space-y-4 p-3">
          {pending.length === 0 && <div className="rounded-xl bg-card p-8 text-center text-muted"><div className="text-4xl">✅</div>No pending exceptions</div>}
          {pending.map((a) => (
            <div key={a.approval_id} id={`ap-${a.approval_id}`} className={`slide-in overflow-hidden rounded-2xl bg-card shadow-md ${focusId === a.approval_id ? 'ring-4 ring-saffron' : ''}`}>
              <div className="border-l-8 border-saffron bg-saffron/10 p-4">
                <div className="flex flex-wrap gap-2">
                  {a.approval.reasons.map((r: string) => (
                    <span key={r} className="rounded-full bg-saffron px-2.5 py-1 text-xs font-bold text-white">{REASON[r]?.icon} {REASON[r]?.label ?? r}</span>
                  ))}
                  <span className="ml-auto text-sm font-bold text-saffron-d">at risk {inr(a.approval.value_at_risk_inr)}</span>
                </div>
                <div className="mt-2 text-[15px] leading-snug">{a.approval.summary}</div>
                <div className="mt-1 text-sm text-muted">GRN #{a.grn_no} · {a.vendor} · challan {a.challan_no}{a.truck_no ? ` · ${a.truck_no}` : ''}</div>
              </div>
              <div className="grid grid-cols-[1fr_auto] gap-3 p-4 text-[15px]">
                <div className="space-y-1">
                  {a.lines.map((l: any) => (
                    <div key={l.line_no}><b>{l.qty} {l.uom}</b> {l.item}{l.po_expected_today != null && <span className="text-muted"> · PO {l.po_expected_today}</span>}</div>
                  ))}
                  <div className="text-sm text-muted">Logged by <b>{a.approval.requested_by}</b> · {when(a.posted_at)}</div>
                  <div className="text-sm">Vendor: reliability <b>{Math.round(a.vendor_reliability * 100)}%</b>{a.vendor_issues_30d > 0 && <> · <b>{a.vendor_issues_30d}</b> issues in 30 days</>}</div>
                  <div className="text-sm text-muted">Heard: “{a.evidence?.confirm_transcript ?? (a.evidence?.tapped ? 'tapped Confirm' : '—')}”{a.evidence?.geo?.lat && ' · 📍 on site'}</div>
                </div>
                {a.photo_id ? <img src={`/api/photos/${a.photo_id}`} onClick={() => setZoom(a.photo_id)} className="h-24 w-20 cursor-zoom-in rounded-lg object-cover" />
                  : <div className="grid h-24 w-20 place-items-center rounded-lg bg-ink/5 text-center text-[11px] text-muted">voice only</div>}
              </div>
              <div className="space-y-2 px-4 pb-4">
                <input className="w-full rounded-lg border border-line px-3 py-2" placeholder="Note, e.g. raise debit note"
                  value={notes[a.approval_id] ?? ''} onChange={(e) => setNotes({ ...notes, [a.approval_id]: e.target.value })} />
                <div className="flex gap-3">
                  <button disabled={busy === a.approval_id} className="h-14 flex-1 rounded-xl bg-ok text-lg font-bold text-white disabled:opacity-50" onClick={() => decide(a, 'approved')}>Approve</button>
                  <button disabled={busy === a.approval_id} className="h-14 flex-1 rounded-xl bg-bad text-lg font-bold text-white disabled:opacity-50" onClick={() => decide(a, 'rejected')}>Reject</button>
                </div>
                <div className="text-center text-[11px] text-muted">Reject = accept the goods but put the vendor's payment on hold</div>
                <a className="block text-center text-sm font-semibold text-[#128C7E]" target="_blank" rel="noreferrer"
                  href={`https://wa.me/?text=${encodeURIComponent(`AI Munshi · GRN ${a.grn_no} · ${a.vendor} · challan ${a.challan_no} · ${a.approval.reasons.join(', ')}${a.approval.value_at_risk_inr ? ` · Rs ${a.approval.value_at_risk_inr} at risk` : ''} · ${location.origin}/pm?approval=${a.approval_id}`)}`}>📲 Share on WhatsApp</a>
              </div>
            </div>
          ))}
        </div>
      )}

      {tab === 'history' && (
        <div className="space-y-2 p-3">
          <div className="rounded-xl bg-card p-3 text-sm">
            <b>{decided.length}</b> decisions · <span className="text-ok">{approvedN} approved</span> · <span className="text-bad">{decided.length - approvedN} rejected</span>
          </div>
          {decided.map((a) => (
            <div key={a.approval_id} className="rounded-xl bg-card p-3 text-sm shadow-sm">
              <div className="flex items-center justify-between">
                <span className="font-bold">GRN #{a.grn_no} · {a.vendor.split(' ')[0]}</span>
                <span className={`rounded-full px-2 py-0.5 text-xs font-bold text-white ${a.approval.status === 'approved' ? 'bg-ok' : 'bg-bad'}`}>
                  {a.approval.status}{a.payment_hold ? ' · payment hold' : ''}
                </span>
              </div>
              <div className="mt-1 text-muted">{a.approval.reasons.map((r: string) => REASON[r]?.label ?? r).join(', ')} · {inr(a.approval.value_at_risk_inr)}</div>
              <div className="mt-1">👤 <b>{a.approval.decided_by}</b> · {when(a.approval.decided_at)}{a.approval.note && <> · “{a.approval.note}”</>}</div>
              <div className="text-xs text-muted">requested by {a.approval.requested_by} · {when(a.approval.requested_at)}</div>
            </div>
          ))}
        </div>
      )}
      {tab === 'report' && <DailyReport />}
      {tab === 'ask' && (
        <div className="space-y-3 p-3">
          <div className="rounded-xl bg-card p-3 text-sm text-muted">
            Ask about your site's data. Answers come from governed, de-identified BigQuery data through a read-only
            analyst agent that can only see <b>{me.site === 'MAA-C' ? 'Chennai' : 'Pune'}</b>.
          </div>
          <div className="flex flex-wrap gap-2">
            {['Which vendor short-supplied most in the last 30 days?', 'Kaun sa material sabse jaldi khatam hoga?',
              'Is mahine kitne approvals reject hue?', 'How much cement did we receive this week?'].map((ex) => (
              <button key={ex} onClick={() => setQ(ex)} className="rounded-full border border-line bg-card px-3 py-1 text-xs">{ex}</button>
            ))}
          </div>
          {chat.map((c, i) => (
            <div key={i} className="space-y-2">
              <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-md bg-paper px-4 py-2 text-[15px] shadow-sm">{c.q}</div>
              {c.a && (
                <div className="max-w-[92%] rounded-2xl rounded-bl-md bg-ink px-4 py-3 text-[15px] text-white">
                  <div>{c.a.answer}</div>
                  <div className="mt-2 text-[11px] text-white/50">
                    {(c.a.latency_ms / 1000).toFixed(1)} s · {c.a.tokens_in + c.a.tokens_out} tokens · {c.a.sql.length} quer{c.a.sql.length === 1 ? 'y' : 'ies'}
                    {c.a.sql.length > 0 && <details className="mt-1"><summary className="cursor-pointer">SQL</summary><pre className="mt-1 whitespace-pre-wrap text-[10px] text-white/70">{c.a.sql.join('\n\n')}</pre></details>}
                  </div>
                </div>
              )}
              {c.err && <div className="rounded-lg bg-bad/10 px-3 py-2 text-sm text-bad">{c.err}</div>}
              {!c.a && !c.err && <div className="text-sm text-muted">Checking the data…</div>}
            </div>
          ))}
          <form className="sticky bottom-2 flex gap-2" onSubmit={async (e) => {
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
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask in Hindi or English…" className="flex-1 rounded-xl border border-line bg-card px-4 py-3" />
            <button disabled={asking || !q.trim()} className="rounded-xl bg-ink px-5 font-bold text-white disabled:opacity-40">Ask</button>
          </form>
        </div>
      )}
      {zoom && <div className="fixed inset-0 z-50 grid place-items-center bg-black/90 p-2" onClick={() => setZoom(null)}><img src={`/api/photos/${zoom}`} className="max-h-full max-w-full" /></div>}
    </div>
  )
}
