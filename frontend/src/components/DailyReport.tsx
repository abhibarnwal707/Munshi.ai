// Daily bilingual site report (NEXT_PHASE 3.4): numbers from the ledger, prose by Gemini Flash, every number
// re-checked against the ledger before it is shown. Print / Save as PDF uses the browser's print dialog.
import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import { token } from '../lib/auth'
import { Button, Icon } from './ui'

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
    <div className="space-y-3 p-3 lg:grid lg:grid-cols-[minmax(0,1fr)_380px] lg:items-start lg:gap-4 lg:space-y-0 lg:p-3">
      <div className="space-y-3">
      <div className="flex gap-2 print:hidden">
        <Button variant="primary" size="lg" icon="report" className="flex-1" disabled={busy} onClick={build}>{busy ? 'Building the report…' : r ? 'Rebuild today’s report' : 'Build today’s report'}</Button>
        {r && <Button size="lg" icon="print" onClick={() => window.print()}>PDF</Button>}
      </div>
      {err && <div className="flex gap-2 rounded-[3px] bg-neg-bg px-3 py-2.5 text-sm text-neg-ink"><Icon name="alert" size={16} className="mt-0.5" />{err}</div>}
      {r && (
        <article className="cut-br overflow-hidden bg-surface">
          <div className="hazard h-1.5" aria-hidden="true" />
          <div className="space-y-5 p-5">
            <div>
              <div className="spec">Daily site report</div>
              <h2 className="mt-1 text-[19px] font-semibold leading-tight">{r.facts?.site} · {r.facts?.day}</h2>
              <p className="mt-1 text-[13px] text-muted">
                {r.source === 'model' ? 'Written by Gemini; every number checked against the ledger' : 'Template text (the model’s prose failed the number check)'}
                {r.created_at ? ` · ${new Date(r.created_at).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}` : ''}
              </p>
            </div>
            <section className="spec-rule pt-4"><h3 className="spec mb-2">English</h3><p className="whitespace-pre-line text-[15px] leading-relaxed">{r.english}</p></section>
            {r.local && <section className="spec-rule pt-4"><h3 className="spec mb-2">{r.language === 'ta' ? 'தமிழ்' : 'हिन्दी'}</h3><p className="whitespace-pre-line text-[15px] leading-relaxed">{r.local}</p></section>}
          </div>
        </article>
      )}
      {!r && !busy && <div className="cut-br bg-surface p-5 text-[14px] text-muted">No report yet today. Auto-built at 19:00.</div>}
      </div>
      <div className="cut-br space-y-3 bg-surface p-5 print:hidden">
        <div>
          <h3 className="text-[15px] font-semibold">Send to accounts</h3>
          <p className="text-[13px] text-muted">Posted goods receipts, last 30 days</p>
        </div>
        <div className="grid grid-cols-2 gap-2">
          {[['tally', 'Tally XML'], ['sap', 'SAP CSV']].map(([f, label]) => (
            <Button key={f} size="lg" icon="download" onClick={() => download(f)}>{label}</Button>
          ))}
        </div>
        <button className="press flex w-full items-center justify-between rounded-[3px] border-t border-rule pt-3 text-left text-[14px] font-semibold" onClick={async () => {
          try { window.open((await api<{ url: string }>('/api/analytics/looker-link')).url, '_blank', 'noopener') } catch (e) { setErr((e as Error).message) }
        }}><span className="flex items-center gap-2"><Icon name="chart" size={18} />Open the dashboard in Looker Studio</span><Icon name="chevron" size={18} className="text-steel" /></button>
      </div>
    </div>
  )
}
