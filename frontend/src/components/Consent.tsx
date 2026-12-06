// Data notice shown once per account on this device (DPDP Act 2023 basics: notice, purpose, retention).
import { useState } from 'react'
import { api } from '../lib/api'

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
  return (
    <div className="mx-auto flex min-h-full max-w-md flex-col gap-4 bg-paper p-6">
      <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-saffron-d">AI Munshi · Data notice</div>
      <h1 className="text-2xl font-bold text-ink">What Munshi records, and why</h1>
      <ul className="list-disc space-y-2 pl-5 text-[15px] text-ink-2">
        <li><b>Your voice</b> is streamed to Google Gemini to understand the entry. Audio is not stored, except offline voice notes, which are deleted after 30 days.</li>
        <li><b>What you said</b> (the transcript) is kept with each entry as proof of your confirmation, and removed after 90 days.</li>
        <li><b>Challan photos and GPS location</b> are kept with the goods receipt as evidence for disputes with the vendor.</li>
        <li>Data is used only for site records (deliveries, attendance, petty cash, approvals). Reports and analytics replace people's names with codes.</li>
        <li>Only your site's team can see your site's entries.</li>
      </ul>
      <div className="text-sm text-muted">Hindi: आपकी आवाज़ सिर्फ़ एंट्री समझने के लिए भेजी जाती है; बोले गए शब्द 90 दिन बाद हटा दिए जाते हैं। · Tamil: உங்கள் பேச்சு பதிவு செய்வதற்கு மட்டுமே; 90 நாட்களில் நீக்கப்படும்.</div>
      <button disabled={busy} onClick={accept} className="mt-2 h-14 rounded-xl bg-ink text-lg font-bold text-white disabled:opacity-50">I understand, continue</button>
    </div>
  )
}
