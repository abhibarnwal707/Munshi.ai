// Daily bilingual site report (NEXT_PHASE 3.4): numbers from the ledger, prose by Gemini Flash, every number
// re-checked against the ledger before it is shown. Print / Save as PDF uses the browser's print dialog.
import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import { token } from '../lib/auth'

type Report = { english: string; local?: string | null; language: string; source: 'model' | 'template'; facts: any; created_at?: string; by?: string }

export function DailyReport() {
  const [r, setR] = useState<Report | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { api<Report>('/api/reports/daily/latest').then(setR).catch(() => {}) }, [])

  async function download(fmt: string) {
    const r = await fetch(`/api/export/grns?fmt=${fmt}`, { headers: { Authorization: `Bearer ${token()}` } })
    if (!r.ok) { setErr(`Export failed (${r.status})`); return }
    const name = /filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') ?? '')?.[1] ?? `munshi-${fmt}`
    const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(await r.blob()), download: name })
    a.click()
  }

  async function build() {
    setBusy(true); setErr(null)
    try { setR(await api<Report>('/api/reports/daily', { method: 'POST' })) } catch (e) { setErr((e as Error).message) }
    setBusy(false)
  }

  return (
    <div className="space-y-3 p-4">
      <div className="flex gap-2 print:hidden">
        <button disabled={busy} onClick={build} className="flex-1 rounded-xl bg-ink py-3 font-bold text-white disabled:opacity-50">{busy ? 'Building…' : "📋 Build today's report"}</button>
        {r && <button onClick={() => window.print()} className="rounded-xl border border-line bg-card px-4 font-semibold">🖨 PDF</button>}
      </div>
      {err && <div className="rounded-lg bg-bad/10 px-3 py-2 text-sm text-bad">{err}</div>}
      {r && (
        <article className="space-y-4 rounded-2xl bg-card p-4 shadow-sm">
          <div className="text-xs text-muted">
            {r.facts?.site} · {r.facts?.day} · {r.source === 'model' ? 'Gemini prose, every number checked against the ledger' : 'template (model prose failed the number check)'}
            {r.created_at ? ` · ${new Date(r.created_at).toLocaleString()}` : ''}
          </div>
          <section><h3 className="mb-1 text-sm font-bold uppercase tracking-wide text-ink-2">English</h3><p className="whitespace-pre-line text-[15px] leading-relaxed">{r.english}</p></section>
          {r.local && <section><h3 className="mb-1 text-sm font-bold uppercase tracking-wide text-ink-2">{r.language === 'ta' ? 'தமிழ்' : 'हिन्दी'}</h3><p className="whitespace-pre-line text-[15px] leading-relaxed">{r.local}</p></section>}
        </article>
      )}
      {!r && !busy && <div className="text-center text-sm text-muted">No report yet today.</div>}
      <div className="print:hidden rounded-2xl bg-card p-4 shadow-sm">
        <button className="mb-3 w-full rounded-xl bg-[#4285F4] py-3 font-bold text-white" onClick={async () => {
          try { window.open((await api<{ url: string }>('/api/analytics/looker-link')).url, '_blank', 'noopener') } catch (e) { setErr((e as Error).message) }
        }}>📊 Open the dashboard in Looker Studio</button>
        <div className="mb-2 text-sm font-bold uppercase tracking-wide text-ink-2">Send to accounts (last 30 days, posted GRNs)</div>
        <div className="flex gap-2">
          {[['tally', 'Tally Prime XML'], ['sap', 'SAP GR CSV']].map(([f, label]) => (
            <button key={f} className="flex-1 rounded-xl border border-line py-3 font-semibold" onClick={() => download(f)}>⬇ {label}</button>
          ))}
        </div>
      </div>
    </div>
  )
}
