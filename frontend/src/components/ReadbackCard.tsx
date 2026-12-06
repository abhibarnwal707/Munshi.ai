import { useEffect, useState } from 'react'

export type Card = {
  kind: 'delivery' | 'attendance' | 'expense' | 'issue' | 'posted' | 'reversed' | 'blocked'
  draft_id?: string
  readback: Record<string, any>
  previous?: Record<string, any>
  next_action?: string
  exceptions?: any[]
  original_grn?: string
  posted?: Record<string, any>
  postedAt?: number
  reversed?: Record<string, any>
  approval?: Record<string, any>
}

const EXC_LABEL: Record<string, string> = {
  SHORTAGE: 'Shortage', OVER_RATE: 'Over rate', TRUCK_MISMATCH: 'Truck mismatch', DUPLICATE_CHALLAN: 'Duplicate',
  LOW_CONFIDENCE_FIELD: 'Re-check', ITEM_MISMATCH: 'Item mismatch', EXCESS: 'Excess', NO_OPEN_PO: 'No PO',
}

/** Improvement G: show what changed after a correction, e.g. ~~4471~~ 4417. */
function Diff({ now, before }: { now: any; before?: any }) {
  if (before == null || before === now) return <>{now}</>
  return (<><s className="mr-1.5 text-bad/70">{before}</s><span>{now}</span></>)
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1">
      <span className="text-sm text-muted">{k}</span>
      <span className="text-right text-[17px] font-semibold">{v}</span>
    </div>
  )
}

export function ReadbackCard({ card, onConfirm, onUndo, onClose }: {
  card: Card; onConfirm: (draftId: string) => void; onUndo: () => void; onClose: () => void
}) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 500); return () => clearInterval(t) }, [])
  const rb = card.readback ?? {}
  const prev = card.previous
  const undoLeft = card.postedAt ? Math.max(0, 120 - Math.floor((now - card.postedAt) / 1000)) : 0
  const pendingPM = card.posted?.pending_exceptions?.length > 0
  const isDelivery = !!rb.vendor

  let title = 'Entry'
  let tone = 'border-ink'
  if (card.kind === 'delivery') { title = `Read-back · ${card.draft_id}`; tone = card.next_action === 'POST_WITH_APPROVAL' ? 'border-warn' : 'border-ink' }
  if (card.kind === 'attendance') title = 'Attendance · ' + (card.posted ? 'saved ✓' : card.draft_id)
  if (card.kind === 'expense') title = 'Petty cash · ' + (card.posted ? 'saved ✓' : card.draft_id)
  if (card.kind === 'issue') title = 'Material issued · ' + (card.posted ? 'saved ✓' : card.draft_id)
  if (card.kind === 'posted') {
    const nos = card.posted?.grn_nos ?? [card.posted?.grn_no]
    title = nos.length > 1 ? `GRN ${nos.map((n: number) => '#' + n).join(', ')} posted` : `GRN #${nos[0]} posted`
    tone = pendingPM ? 'border-warn' : 'border-ok'
  }
  if (card.kind === 'reversed') { title = `GRN #${card.reversed?.grn_no} reversed`; tone = 'border-muted' }
  if (card.kind === 'blocked') { title = 'Blocked'; tone = 'border-bad' }

  return (
    <div className={`slide-in rounded-2xl border-l-8 ${tone} bg-card p-4 shadow-md`}>
      <div className="mb-2 flex items-center justify-between">
        <div className="text-sm font-bold uppercase tracking-wide text-ink-2">{title}</div>
        <button className="text-muted" onClick={onClose} aria-label="close">✕</button>
      </div>

      {isDelivery && (rb.lines?.length ?? 0) > 1 && (
        <>
          <Row k="Vendor" v={rb.vendor} />
          {rb.lines.map((l: any) => (
            <Row key={l.line_no} k={`Item ${l.line_no}`} v={<>{l.item} · {l.qty} {l.uom}{l.qty_as_spoken && <span className="ml-1 text-sm font-normal text-muted">({l.qty_as_spoken})</span>}</>} />
          ))}
          <Row k="Challan" v={<span className="tabular tracking-[0.2em]">{rb.challan_digits}</span>} />
        </>
      )}
      {isDelivery && (rb.lines?.length ?? 1) <= 1 && (
        <>
          <Row k="Vendor" v={rb.vendor} />
          <Row k="Item" v={<>{rb.item}{rb.item_inferred_from_po && <span className="ml-1 text-xs font-normal text-muted">(from PO)</span>}</>} />
          <Row k="Qty" v={<><Diff now={`${rb.qty} ${rb.uom}`} before={prev ? `${prev.qty} ${prev.uom}` : undefined} />
            {rb.po_expected_today != null && <span className={`ml-2 text-sm ${rb.po_expected_today !== rb.qty ? 'text-bad' : 'text-muted'}`}>(PO {rb.po_expected_today})</span>}</>} />
          {rb.qty_as_spoken && <Row k="Spoken" v={<span className="text-base font-normal">{rb.qty_as_spoken}</span>} />}
          <Row k="Challan" v={<span className="tabular tracking-[0.2em]"><Diff now={rb.challan_digits} before={prev?.challan_digits} /></span>} />
          {rb.challan_qty != null && <Row k="On challan" v={`${rb.challan_qty} ${rb.uom}`} />}
        </>
      )}
      {card.kind === 'attendance' && (
        <>
          <Row k="Present" v={rb.total} />
          {Object.entries(rb.role_counts ?? {}).map(([r, n]) => <Row key={r} k={r} v={String(n)} />)}
          <Row k="Absent" v={(rb.absent ?? []).join(', ') || '—'} />
        </>
      )}
      {card.kind === 'expense' && (<><Row k="Amount" v={`₹${rb.amount}`} /><Row k="For" v={rb.category} /></>)}
      {card.kind === 'issue' && (<><Row k="Item" v={rb.item} /><Row k="Qty" v={`${rb.qty} ${rb.uom}`} /><Row k="Given to" v={rb.to} />{rb.stock_after != null && <Row k="Stock after" v={`${rb.stock_after} ${rb.uom}`} />}</>)}

      {(card.exceptions?.length ?? 0) > 0 && (
        <div className="mt-2 space-y-1">
          {card.exceptions!.map((e, i) => (
            <div key={i} className={`rounded-lg px-3 py-1.5 text-sm ${e.next_action === 'BLOCK' ? 'bg-bad/10 text-bad' : e.next_action === 'PROCEED' ? 'bg-ok/10 text-ok' : 'bg-warn/15 text-warn'}`}>
              <b>{EXC_LABEL[e.type] ?? e.type}</b> · {e.message_hi}
            </div>
          ))}
        </div>
      )}
      {card.kind === 'blocked' && card.original_grn && <div className="mt-2 text-sm">Original entry: <b>GRN #{card.original_grn}</b></div>}

      {card.kind === 'posted' && (
        <div className="mt-2 space-y-1 text-[15px]">
          {pendingPM ? (
            <div className="rounded-lg bg-warn/15 px-3 py-2 text-warn">⏳ PM approval: {card.posted!.pending_exceptions.join(', ')}
              {(card.posted!.whatsapp_url ?? card.posted!.results?.find((x: any) => x.whatsapp_url)?.whatsapp_url) && (
                <a className="mt-2 flex h-11 items-center justify-center rounded-lg bg-[#25D366] font-bold text-white" target="_blank" rel="noreferrer"
                  href={card.posted!.whatsapp_url ?? card.posted!.results.find((x: any) => x.whatsapp_url).whatsapp_url}>📲 Send to PM on WhatsApp</a>
              )}
            </div>
          ) : <div className="rounded-lg bg-ok/10 px-3 py-2 text-ok">✓ Posted to GRN, inventory & ledger</div>}
          {card.approval && (
            <div className={`rounded-lg px-3 py-2 font-semibold ${card.approval.decision === 'approved' ? 'bg-ok text-white' : 'bg-bad text-white'}`}>
              PM {card.approval.decision} {card.approval.note ? `· ${card.approval.note}` : ''}
            </div>
          )}
          {card.posted?.stock?.low && <div className="rounded-lg bg-ink/5 px-3 py-2">📦 Stock: {card.posted.stock.stock} ({card.posted.stock.days_left} days left)</div>}
        </div>
      )}

      <div className="mt-3 flex gap-3">
        {card.draft_id && !card.posted && (
          <button className="h-14 flex-1 rounded-xl bg-ink text-lg font-bold text-white active:scale-[.98]" onClick={() => onConfirm(card.draft_id!)}>Confirm ✓</button>
        )}
        {card.kind === 'posted' && undoLeft > 0 && (
          <button className="h-14 flex-1 rounded-xl border-2 border-ink text-lg font-bold text-ink active:scale-[.98]" onClick={onUndo}>
            Undo <span className="tabular text-sm font-normal">({Math.floor(undoLeft / 60)}:{String(undoLeft % 60).padStart(2, '0')})</span>
          </button>
        )}
      </div>
    </div>
  )
}
