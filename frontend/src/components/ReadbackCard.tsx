import { useEffect, useState } from 'react'
import { Button, Icon, Pill } from './ui'
import type { Correction } from '../lib/corrections'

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
  MISSING_FIELD: 'Missing detail', UNKNOWN_VENDOR: 'Unknown vendor', UNKNOWN_ITEM: 'Unknown item',
  SUSPECTED_DUPLICATE: 'Possible re-billing', DUPLICATE_PHOTO: 'Photo used before',
}

type Lang = 'hi' | 'ta' | 'en'
const YES: Record<Lang, string> = { hi: 'हाँ', ta: 'ஆமா', en: 'Yes' }
const NO: Record<Lang, string> = { hi: 'नहीं', ta: 'இல்ல', en: 'No' }
const ASK: Record<Lang, string> = {
  hi: 'Sahi hai? “haan” boliye, ya tap karein', ta: 'Sariya? “aamaa” sollunga, illa tap pannunga', en: 'Is this right? Say “yes”, or tap',
}
const msgIn = (e: any, lang: Lang) => (lang === 'ta' ? e.message_ta : lang === 'en' ? e.message_en : e.message_hi) || e.message_en || e.message_hi
const digitsOnly = (v: any) => String(v ?? '').replace(/\D/g, '')

/** Show what changed after a correction, e.g. ~~4471~~ 4417. */
function Diff({ now, before }: { now: any; before?: any }) {
  if (before == null || before === now) return <>{now}</>
  return (<><s className="mr-2 font-normal text-negative/70 decoration-2">{before}</s><span>{now}</span></>)
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-dashed border-control py-2 last:border-0">
      <span className="text-[13px] text-muted">{k}</span>
      <span className="text-right text-[17px] font-semibold">{v}</span>
    </div>
  )
}

/** The read-back as a printed goods-receipt slip: status band, the fields, the challan digits large. */
export function ReadbackCard({ card, awaiting = false, queued = false, lang = 'hi', corrections = [], onConfirm, onReject, onUndo, onClose }: {
  card: Card; awaiting?: boolean; queued?: boolean; lang?: string; corrections?: Correction[]
  onConfirm: (draftId: string) => void; onReject?: () => void; onUndo: () => void; onClose: () => void
}) {
  const L: Lang = lang === 'ta' || lang === 'en' ? lang : 'hi'
  const [now, setNow] = useState(Date.now())
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 500); return () => clearInterval(t) }, [])
  const rb = card.readback ?? {}
  const prev = card.previous
  const undoLeft = card.postedAt ? Math.max(0, 120 - Math.floor((now - card.postedAt) / 1000)) : 0
  const pendingPM = card.posted?.pending_exceptions?.length > 0
  const isDelivery = !!rb.vendor
  const single = (rb.lines?.length ?? 1) <= 1
  // a correction spoken inside one sentence ("400… nahi nahi, 380") gives one draft: show it from the transcript
  const qtyFix = single ? corrections.find((c) => c.to === digitsOnly(rb.qty)) : undefined
  const chFix = corrections.find((c) => c.to === (digitsOnly(rb.challan_no) || digitsOnly(rb.challan_digits)))
  const spaced = (d: string) => (String(rb.challan_digits ?? '').includes(' ') ? d.split('').join(' ') : d)
  const qtyBefore = prev ? `${prev.qty} ${prev.uom}` : qtyFix ? `${qtyFix.from} ${rb.uom}` : undefined
  const chBefore = single && prev?.challan_digits && prev.challan_digits !== rb.challan_digits ? prev.challan_digits : chFix ? spaced(chFix.from) : undefined
  const corrected = isDelivery && !card.posted && ((qtyBefore != null && qtyBefore !== `${rb.qty} ${rb.uom}`) || chBefore != null)

  let title = 'Entry'
  let state: { label: string; tone: 'neutral' | 'warning' | 'positive' | 'negative' } = { label: 'Check and confirm', tone: 'neutral' }
  if (card.kind === 'delivery') { title = 'Goods receipt'; state = card.next_action === 'POST_WITH_APPROVAL' ? { label: 'Needs PM approval', tone: 'warning' } : { label: 'Check and confirm', tone: 'neutral' } }
  if (card.kind === 'attendance') { title = 'Attendance'; state = card.posted ? { label: 'Saved', tone: 'positive' } : state }
  if (card.kind === 'expense') { title = 'Petty cash'; state = card.posted ? { label: 'Saved', tone: 'positive' } : state }
  if (card.kind === 'issue') { title = 'Material issued'; state = card.posted ? { label: 'Saved', tone: 'positive' } : state }
  if (card.kind === 'posted') {
    const nos = card.posted?.grn_nos ?? [card.posted?.grn_no]
    title = nos.length > 1 ? `GRN ${nos.map((n: number) => '#' + n).join(', ')}` : `GRN #${nos[0]}`
    state = card.approval ? (card.approval.decision === 'approved' ? { label: 'Posted · PM approved', tone: 'positive' } : { label: 'Posted · PM rejected, payment on hold', tone: 'negative' })
      : pendingPM ? { label: 'Posted · PM approval pending', tone: 'warning' } : { label: 'Posted', tone: 'positive' }
  }
  if (card.kind === 'reversed') { title = `GRN #${card.reversed?.grn_no}`; state = { label: 'Reversed', tone: 'neutral' } }
  if (card.kind === 'blocked') { title = 'Not saved'; state = { label: 'Blocked', tone: 'negative' } }
  const band = state.tone === 'positive' ? 'bg-positive' : state.tone === 'warning' ? 'bg-amber' : state.tone === 'negative' ? 'bg-negative' : 'hazard'

  return (
    <div className={`slide-in cut-br overflow-hidden bg-surface ${awaiting ? 'outline outline-2 -outline-offset-2 outline-ink' : ''}`} role="region" aria-label={title}>
      <div className={`h-1.5 ${band}`} aria-hidden="true" />
      <div className="p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="spec">{title}</div>
            <div className="mt-1 flex flex-wrap gap-1.5"><Pill tone={state.tone}>{state.label}</Pill>{corrected && <Pill tone="signal">Corrected</Pill>}</div>
          </div>
          <button className="press -mr-2 -mt-2 grid h-11 w-11 place-items-center rounded-[3px] text-muted hover:bg-raised" onClick={onClose} aria-label="Close"><Icon name="x" size={18} /></button>
        </div>

        {isDelivery && (
          <div className="mt-3 bg-ground px-3 py-2.5">
            <div className="spec">Challan no.</div>
            <div className="tabular mt-0.5 text-[30px] font-semibold leading-none tracking-[0.18em]"><Diff now={rb.challan_digits} before={chBefore} /></div>
          </div>
        )}

        <div className="mt-2">
          {isDelivery && (rb.lines?.length ?? 0) > 1 && (
            <>
              <Row k="Vendor" v={rb.vendor} />
              {rb.lines.map((l: any) => (
                <Row key={l.line_no} k={`Item ${l.line_no}`} v={<>{l.item} · {l.qty} {l.uom}{l.qty_as_spoken && <span className="ml-1 text-sm font-normal text-muted">({l.qty_as_spoken})</span>}</>} />
              ))}
            </>
          )}
          {isDelivery && (rb.lines?.length ?? 1) <= 1 && (
            <>
              <Row k="Vendor" v={rb.vendor} />
              <Row k="Item" v={<>{rb.item}{rb.item_inferred_from_po && <span className="ml-1 text-xs font-normal text-muted">(from PO)</span>}</>} />
              <Row k="Quantity" v={<span className="tabular"><Diff now={`${rb.qty} ${rb.uom}`} before={qtyBefore} />
                {rb.po_expected_today != null && <span className={`ml-2 text-sm font-medium ${rb.po_expected_today !== rb.qty ? 'text-negative' : 'text-muted'}`}>PO {rb.po_expected_today}</span>}</span>} />
              {rb.qty_as_spoken && <Row k="You said" v={<span className="text-[15px] font-normal">{rb.qty_as_spoken}</span>} />}
              {rb.challan_qty != null && <Row k="On the challan" v={<span className="tabular">{rb.challan_qty} {rb.uom}</span>} />}
            </>
          )}
          {card.kind === 'attendance' && (
            <>
              <Row k="Total present" v={<span className="tabular text-[22px]">{rb.total}</span>} />
              {Object.entries(rb.role_counts ?? {}).map(([r, n]) => <Row key={r} k={r.charAt(0).toUpperCase() + r.slice(1)} v={<span className="tabular">{String(n)}</span>} />)}
              <Row k="Absent" v={(rb.absent ?? []).join(', ') || '—'} />
            </>
          )}
          {card.kind === 'expense' && (<><Row k="Amount" v={<span className="tabular">₹{rb.amount}</span>} /><Row k="For" v={rb.category} /></>)}
          {card.kind === 'issue' && (<><Row k="Item" v={rb.item} /><Row k="Quantity" v={<span className="tabular">{rb.qty} {rb.uom}</span>} /><Row k="Given to" v={rb.to} />{rb.stock_after != null && <Row k="Stock after" v={<span className="tabular">{rb.stock_after} {rb.uom}</span>} />}</>)}
        </div>

        {(card.exceptions?.length ?? 0) > 0 && (
          <div className="mt-3 space-y-1.5">
            {card.exceptions!.map((e, i) => (
              <div key={i} className={`flex gap-2 rounded-[3px] px-3 py-2 text-sm ${e.next_action === 'BLOCK' ? 'bg-neg-bg text-neg-ink' : e.next_action === 'PROCEED' ? 'bg-pos-bg text-pos-ink' : 'bg-warn-bg text-warn-ink'}`}>
                <Icon name={e.next_action === 'PROCEED' ? 'check' : 'alert'} size={16} className="mt-0.5" />
                <span><b className="font-semibold">{EXC_LABEL[e.type] ?? e.type}</b> · {msgIn(e, L)}
                  {L !== 'en' && e.message_en && <span className="mt-0.5 block text-[13px] opacity-80">{e.message_en}</span>}</span>
              </div>
            ))}
          </div>
        )}
        {card.kind === 'blocked' && card.original_grn && <div className="mt-2 text-sm">Already recorded as <b>GRN #{card.original_grn}</b>.</div>}

        {card.kind === 'posted' && (
          <div className="mt-3 space-y-2 text-[15px]">
            {pendingPM && !card.approval ? (
              <div className="rounded-[3px] bg-warn-bg px-3 py-2.5 text-warn-ink">
                <div className="flex gap-2"><Icon name="clock" size={18} className="mt-0.5" /><span>Sent to the PM: {card.posted!.pending_exceptions.map((x: string) => EXC_LABEL[x] ?? x).join(', ')}. Munshi will tell you the decision.</span></div>
                {(card.posted!.whatsapp_url ?? card.posted!.results?.find((x: any) => x.whatsapp_url)?.whatsapp_url) && (
                  <a className="press mt-2 flex h-11 items-center justify-center gap-2 rounded-[3px] bg-ink font-semibold text-white" target="_blank" rel="noreferrer"
                    href={card.posted!.whatsapp_url ?? card.posted!.results.find((x: any) => x.whatsapp_url).whatsapp_url}><Icon name="share" size={18} />Also send to the PM on WhatsApp</a>
                )}
              </div>
            ) : !card.approval && <div className="flex gap-2 rounded-[3px] bg-pos-bg px-3 py-2.5 text-pos-ink"><Icon name="check" size={18} className="mt-0.5" />Posted to goods receipt, stock and ledger.</div>}
            {card.approval && (
              <div className={`flex gap-2 rounded-[3px] px-3 py-2.5 font-semibold ${card.approval.decision === 'approved' ? 'bg-positive text-white' : 'bg-negative text-white'}`}>
                <Icon name={card.approval.decision === 'approved' ? 'check' : 'x'} size={18} className="mt-0.5" />
                PM {card.approval.decision}{card.approval.note ? ` · ${card.approval.note}` : ''}
              </div>
            )}
            {card.posted?.stock?.low && <div className="flex gap-2 rounded-[3px] bg-ground px-3 py-2.5"><Icon name="box" size={18} className="mt-0.5" />Stock low: {card.posted.stock.stock} left, about {card.posted.stock.days_left} days.</div>}
          </div>
        )}

        {card.draft_id && !card.posted && (
          <div className="mt-4">
            <div className={`mb-2 flex items-center gap-2 text-[13px] font-semibold ${awaiting ? 'text-ink' : 'text-muted'}`}>
              <span className={`h-2 w-2 rounded-full ${awaiting ? 'blink bg-signal' : 'bg-control'}`} />
              {queued ? 'Munshi is reconnecting. Your tap will be sent when it is back.' : awaiting ? ASK[L] : 'Listen to the read-back…'}
            </div>
            <div className="grid grid-cols-[1.4fr_1fr] gap-2">
              <button disabled={!awaiting} onClick={() => onConfirm(card.draft_id!)}
                className="press flex h-14 items-center justify-center gap-2 rounded-[3px] bg-positive text-[17px] font-bold text-white disabled:bg-raised disabled:text-steel">
                <Icon name="check" size={20} stroke={2.5} />{YES[L]}{L !== 'en' && <span className="text-[14px] font-semibold opacity-85">· Yes, save</span>}{L === 'en' && <span className="text-[14px] font-semibold opacity-85">· Save</span>}
              </button>
              <button disabled={!awaiting} onClick={() => onReject?.()}
                className="press flex h-14 items-center justify-center gap-2 rounded-[3px] border border-control bg-surface text-[17px] font-bold text-negative hover:border-negative disabled:border-raised disabled:text-steel">
                <Icon name="x" size={20} stroke={2.5} />{NO[L]}{L !== 'en' && <span className="text-[14px] font-semibold opacity-85">· No</span>}
              </button>
            </div>
          </div>
        )}
        {card.kind === 'posted' && undoLeft > 0 && (
          <div className="mt-4">
            <Button variant="secondary" size="xl" icon="undo" className="w-full" onClick={onUndo}>
              Undo <span className="tabular font-normal text-muted">{Math.floor(undoLeft / 60)}:{String(undoLeft % 60).padStart(2, '0')}</span>
            </Button>
          </div>
        )}
      </div>
    </div>
  )
}
