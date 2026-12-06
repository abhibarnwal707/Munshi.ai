// Confirmation mode (NEXT_PHASE 2.1): after a read-back, two huge glove/wet-thumb friendly buttons. The supervisor
// can still just say "haan" / "nahi"; the buttons are for when the answer would be lost in noise.
const LABELS: Record<string, { yes: string; no: string; ask: string }> = {
  hi: { yes: 'हाँ ✔', no: 'नहीं ✖', ask: 'Sahi hai? Bolo ya dabao' },
  ta: { yes: 'ஆமா ✔', no: 'இல்லை ✖', ask: 'Sari-yaa? Sollunga illa azhuthunga' },
  en: { yes: 'YES ✔', no: 'NO ✖', ask: 'Is it right? Say it or tap' },
}

export default function ConfirmOverlay({ lang, summary, count, onYes, onNo }: {
  lang: string; summary: string; count: number; onYes: () => void; onNo: () => void
}) {
  const l = LABELS[lang] ?? LABELS.hi
  return (
    <div className="fixed inset-x-0 bottom-0 z-40 mx-auto flex h-[88%] max-w-md flex-col gap-3 rounded-t-3xl bg-ink/95 p-4 pb-[max(1rem,env(safe-area-inset-bottom))] text-white shadow-2xl" role="dialog" aria-label="confirm">
      <div className="text-center">
        <div className="text-sm font-semibold uppercase tracking-widest text-saffron">{l.ask}</div>
        <div className="mt-1 line-clamp-3 text-lg font-bold">{summary}{count > 1 ? ` (+${count - 1})` : ''}</div>
      </div>
      <button onClick={onYes} className="min-h-[40%] flex-1 rounded-3xl bg-[#16a34a] text-5xl font-extrabold tracking-wide shadow-lg active:scale-[0.98]">{l.yes}</button>
      <button onClick={onNo} className="min-h-[40%] flex-1 rounded-3xl bg-[#dc2626] text-5xl font-extrabold tracking-wide shadow-lg active:scale-[0.98]">{l.no}</button>
    </div>
  )
}
