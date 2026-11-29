import { useCallback, useEffect, useRef, useState } from 'react'
import { api, useEvents, type BusEvent } from '../lib/api'
import { feedback } from '../lib/feedback'

type Approval = Record<string, any>
const EXC: Record<string, string> = { SHORTAGE: 'Shortage', OVER_RATE: 'Over rate', TRUCK_MISMATCH: 'Truck mismatch' }

export default function PM() {
  const [items, setItems] = useState<Approval[]>([])
  const [notes, setNotes] = useState<Record<number, string>>({})
  const [busy, setBusy] = useState<number | null>(null)
  const [zoom, setZoom] = useState<string | null>(null)
  const first = useRef(true)

  const load = useCallback(async () => setItems(await api<Approval[]>('/api/approvals')), [])
  useEffect(() => { load(); if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission() }, [load])

  useEvents((e: BusEvent) => {
    if (e.kind === 'approval_requested' && !first.current) {
      feedback('pending')
      if ('Notification' in window && Notification.permission === 'granted' && document.hidden)
        new Notification('AI Munshi: approval needed', { body: `Exception at ${e.site}`, tag: `d${e.delivery_id}` })
    }
    if (['approval_requested', 'human_decision', 'ledger_changed', 'demo_reset'].includes(e.kind)) load()
  }, 0)
  useEffect(() => { const t = setTimeout(() => (first.current = false), 1500); return () => clearTimeout(t) }, [])

  async function decide(id: number, decision: 'approved' | 'rejected') {
    setBusy(id)
    try {
      await api(`/api/approvals/${id}`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision, by: 'Anita Desai (PM)', note: notes[id] || null }) })
      feedback(decision === 'approved' ? 'posted' : 'blocked')
      await load()
    } finally { setBusy(null) }
  }

  const pending = items.filter((a) => a.approval_status === 'pending')
  const decided = items.filter((a) => a.approval_status !== 'pending')

  return (
    <div className="mx-auto min-h-full max-w-md bg-paper pb-10">
      <header className="sticky top-0 z-10 bg-ink px-4 py-4 text-white">
        <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-saffron">AI Munshi · PM</div>
        <div className="text-xl font-bold">Approvals ({pending.length})</div>
      </header>
      <div className="space-y-4 p-3">
        {pending.length === 0 && <div className="rounded-xl bg-card p-6 text-center text-muted">No pending exceptions. ✓</div>}
        {pending.map((a) => (
          <div key={a.delivery_id} className="slide-in overflow-hidden rounded-2xl bg-card shadow-md">
            <div className="border-l-8 border-saffron bg-saffron/10 p-4">
              <div className="text-lg font-bold text-saffron-d">
                {a.exceptions.filter((e: any) => e.status === 'open').map((e: any) => EXC[e.type] ?? e.type).join(' + ')} at {a.site?.split('–')[1]?.trim() ?? a.site}
              </div>
              <div className="mt-1 text-[15px]">
                {a.exceptions.filter((e: any) => e.status === 'open').map((e: any) => (
                  <div key={e.id}>{e.message_en}</div>
                ))}
              </div>
              <div className="mt-1 text-sm text-muted">{a.vendor} · {a.item} · challan {a.challan_no} · GRN #{a.grn_no} · logged by {a.created_by}</div>
            </div>
            {a.photo_id ? (
              <img src={`/api/photos/${a.photo_id}`} onClick={() => setZoom(a.photo_id)} className="h-44 w-full cursor-zoom-in object-cover" alt="challan" />
            ) : <div className="grid h-20 place-items-center bg-ink/5 text-sm text-muted">No photo (voice-only entry)</div>}
            <div className="space-y-1 p-4 text-[15px]">
              <div><b>Agent note:</b> PO expected {a.po_expected ?? '—'}, received {a.qty_accepted} {a.uom}.
                {a.vendor_shortages_30d > 0 && <> Vendor short-supplied <b>{a.vendor_shortages_30d}×</b> in the last 30 days.</>}
                {' '}Reliability {(a.vendor_reliability * 100).toFixed(0)}%.</div>
              <div className="text-sm text-muted">
                Evidence: “{a.evidence?.confirm_transcript ?? (a.evidence?.tapped ? 'tapped Confirm' : '—')}”
                {a.evidence?.geo?.lat && <> · 📍 {a.evidence.geo.lat.toFixed(4)}, {a.evidence.geo.lng.toFixed(4)}</>}
                {a.posted_at && <> · {new Date(a.posted_at).toLocaleTimeString()}</>}
              </div>
              <input className="mt-2 w-full rounded-lg border border-line px-3 py-2" placeholder="Note (optional), e.g. raise debit note"
                value={notes[a.delivery_id] ?? ''} onChange={(e) => setNotes({ ...notes, [a.delivery_id]: e.target.value })} />
              <div className="flex gap-3 pt-2">
                <button disabled={busy === a.delivery_id} className="h-14 flex-1 rounded-xl bg-ok text-lg font-bold text-white disabled:opacity-50" onClick={() => decide(a.delivery_id, 'approved')}>Approve</button>
                <button disabled={busy === a.delivery_id} className="h-14 flex-1 rounded-xl bg-bad text-lg font-bold text-white disabled:opacity-50" onClick={() => decide(a.delivery_id, 'rejected')}>Reject</button>
              </div>
            </div>
          </div>
        ))}
        {decided.length > 0 && <div className="px-1 pt-4 text-sm font-semibold uppercase tracking-wide text-muted">Decided</div>}
        {decided.map((a) => (
          <div key={a.delivery_id} className="flex items-center justify-between rounded-xl bg-card px-4 py-3 text-sm">
            <span>GRN #{a.grn_no} · {a.vendor} · {a.qty_accepted} {a.uom}</span>
            <span className={`rounded-full px-2 py-0.5 font-semibold text-white ${a.approval_status === 'approved' ? 'bg-ok' : 'bg-bad'}`}>{a.approval_status}{a.payment_hold ? ' · hold' : ''}</span>
          </div>
        ))}
      </div>
      {zoom && <div className="fixed inset-0 z-50 grid place-items-center bg-black/90 p-2" onClick={() => setZoom(null)}><img src={`/api/photos/${zoom}`} className="max-h-full max-w-full" /></div>}
    </div>
  )
}
