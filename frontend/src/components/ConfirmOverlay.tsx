// Confirmation mode (NEXT_PHASE 2.1): after a read-back, two huge glove/wet-thumb friendly buttons. The supervisor
// can still just say "haan" / "nahi"; the buttons are for when the answer would be lost in noise.
import { Icon } from './ui'

const LABELS: Record<string, { yes: string; no: string; ask: string; yesSub: string; noSub: string }> = {
  hi: { yes: 'हाँ', no: 'नहीं', ask: 'Sahi hai? Bolo ya dabao', yesSub: 'Save it', noSub: 'Change it' },
  ta: { yes: 'ஆமா', no: 'இல்லை', ask: 'Sari-yaa? Sollunga illa azhuthunga', yesSub: 'Save it', noSub: 'Change it' },
  en: { yes: 'Yes', no: 'No', ask: 'Is it right? Say it or tap', yesSub: 'Save it', noSub: 'Change it' },
}

export default function ConfirmOverlay({ lang, summary, count, onYes, onNo }: {
  lang: string; summary: string; count: number; onYes: () => void; onNo: () => void
}) {
  const l = LABELS[lang] ?? LABELS.hi
  return (
    <div className="fixed inset-x-0 bottom-0 z-40 mx-auto flex h-[88%] max-w-md flex-col bg-ink text-white shadow-[0_-12px_40px_rgba(0,0,0,.35)]" role="dialog" aria-modal="true" aria-label="Confirm the entry">
      <div className="hazard h-2" aria-hidden="true" />
      <div className="flex flex-1 flex-col gap-3 p-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
        <div className="text-center">
          <div className="text-[13px] font-semibold uppercase tracking-[0.08em] text-white/60">{l.ask}</div>
          <div className="mt-1.5 line-clamp-3 text-[19px] font-semibold leading-snug">{summary}{count > 1 ? ` (+${count - 1} more)` : ''}</div>
        </div>
        <button onClick={onYes} className="press flex min-h-[38%] flex-1 flex-col items-center justify-center gap-1 rounded-[4px] bg-positive">
          <span className="flex items-center gap-3 text-[56px] font-bold leading-none"><Icon name="check" size={52} stroke={2.5} />{l.yes}</span>
          <span className="text-[15px] font-medium text-white/85">{l.yesSub}</span>
        </button>
        <button onClick={onNo} className="press flex min-h-[38%] flex-1 flex-col items-center justify-center gap-1 rounded-[4px] bg-negative">
          <span className="flex items-center gap-3 text-[56px] font-bold leading-none"><Icon name="x" size={52} stroke={2.5} />{l.no}</span>
          <span className="text-[15px] font-medium text-white/85">{l.noSub}</span>
        </button>
      </div>
    </div>
  )
}
