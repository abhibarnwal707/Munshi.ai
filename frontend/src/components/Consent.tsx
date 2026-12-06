// Data notice shown once per account on this device (DPDP Act 2023 basics: notice, purpose, retention).
import { useState } from 'react'
import { api } from '../lib/api'
import { Button, Icon, Wordmark, type IconName } from './ui'

const KEY = (uid: number) => `munshi.consent.v1.${uid}`

export function needsConsent(uid: number): boolean {
  try { return !localStorage.getItem(KEY(uid)) } catch { return false }
}

export function ConsentScreen({ uid, onDone }: { uid: number; onDone: () => void }) {
  const [busy, setBusy] = useState(false)
  async function accept() {
    setBusy(true)
    try { await api('/api/me/consent', { method: 'POST' }) } catch { /* recorded next time */ }
    localStorage.setItem(KEY(uid), new Date().toISOString())
    onDone()
  }
  const items: [IconName, string, string][] = [
    ['mic', 'Your voice', 'is streamed to Google Gemini to understand the entry. Audio is not stored, except offline voice notes, which are deleted after 30 days.'],
    ['file', 'What you said', '(the transcript) is kept with each entry as proof of your confirmation, and removed after 90 days.'],
    ['camera', 'Challan photos and GPS location', 'are kept with the goods receipt as evidence for disputes with the vendor.'],
    ['report', 'Site records only', '(deliveries, attendance, petty cash, approvals). Reports and analytics replace people’s names with codes.'],
    ['lock', 'Your site only.', 'Only your site’s team can see your site’s entries.'],
  ]
  return (
    <div className="mx-auto flex min-h-full max-w-md flex-col gap-5 bg-ground px-5 pb-8 pt-[max(1.5rem,env(safe-area-inset-top))]">
      <Wordmark sub="Data notice" />
      <div className="cut-br overflow-hidden bg-surface">
        <div className="hazard h-1.5" aria-hidden="true" />
        <div className="p-5">
          <h1 className="text-[24px] font-semibold leading-tight tracking-[-0.01em]">What Munshi records, and why</h1>
          <ul className="mt-4 space-y-3.5">
            {items.map(([ic, b, rest]) => (
              <li key={b} className="flex gap-3 text-[15px] text-ink-2">
                <span className="grid h-8 w-8 shrink-0 place-items-center rounded-[3px] bg-raised text-ink"><Icon name={ic} size={17} /></span>
                <span><b className="font-semibold text-ink">{b}</b> {rest}</span>
              </li>
            ))}
          </ul>
          <div className="spec-rule mt-5 space-y-1 pt-4 text-[13px] text-muted">
            <p>आपकी आवाज़ सिर्फ़ एंट्री समझने के लिए भेजी जाती है; बोले गए शब्द 90 दिन बाद हटा दिए जाते हैं।</p>
            <p>உங்கள் பேச்சு பதிவு செய்வதற்கு மட்டுமே; 90 நாட்களில் நீக்கப்படும்.</p>
          </div>
        </div>
      </div>
      <Button variant="primary" size="xl" icon="check" disabled={busy} onClick={accept}>I understand, continue</Button>
    </div>
  )
}
