import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { CameraOverlay } from '../components/Camera'
import ConfirmOverlay from '../components/ConfirmOverlay'
import { OfflinePanel } from '../components/OfflinePanel'
import { listEntries, syncAll } from '../lib/offline'
import { ReadbackCard, type Card } from '../components/ReadbackCard'
import { api, uploadPhoto, fmtMs, latencyTone } from '../lib/api'
import { getSession, logout } from '../lib/auth'
import { feedback } from '../lib/feedback'
import { LiveClient, type LiveMsg, type Status } from '../lib/live'

type Bubble = { id: number; role: 'user' | 'agent' | 'system'; text: string; live: boolean }
type ToolRow = { id: number; name: string; ms: number; ok: boolean; note?: string }

const LANG_LABEL: Record<string, string> = { hi: 'Hinglish', ta: 'Tanglish', en: 'English' }
const T = {
  hi: { tap: 'Shuru karne ke liye dabaiye', listening: 'Boliye… sun raha hoon', photo: 'Challan photo', type: 'Likhiye…' },
  ta: { tap: 'Thodanga press pannunga', listening: 'Sollunga… kekkaren', photo: 'Challan photo', type: 'Type pannunga…' },
  en: { tap: 'Tap to start', listening: 'Speak… listening', photo: 'Challan photo', type: 'Type…' },
}

function detectLang(text: string, fallback: string) {
  if (/[஀-௿]/.test(text)) return 'ta'
  if (/[ऀ-ॿ]/.test(text)) return 'hi'
  const l = text.toLowerCase()
  if (/\b(inniki|vandh|seri|podu|illa|venaam|sollunga|enna|aamaa|kambi|jalli)\b/.test(l)) return 'ta'
  if (/\b(aaya|nahi|haan|karo|bag|challan|hai|ka|ki|aaj|theek)\b/.test(l)) return 'hi'
  if (/^[a-z0-9 ,.'?!-]+$/.test(l) && l.split(' ').length > 3) return 'en'
  return fallback
}

export default function Site() {
  const [params] = useSearchParams()
  const me = getSession()!.user
  const site = me.site ?? params.get('site') ?? 'PNQ-B'
  const [usage, setUsage] = useState<{ minutes_left: number; limits: { minutes_per_day: number }; enabled: boolean } | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const refreshUsage = useCallback(() => { api('/api/me/usage').then(setUsage).catch(() => {}) }, [])
  useEffect(() => { refreshUsage() }, [refreshUsage])
  const [basket, setBasket] = useState<any[]>([])
  const [status, setStatus] = useState<Status>('idle')
  const [siteInfo, setSiteInfo] = useState<{ name: string; language: string; supervisor: string } | null>(null)
  const [bubbles, setBubbles] = useState<Bubble[]>([])
  const [card, setCard] = useState<Card | null>(null)
  const [awaitIds, setAwaitIds] = useState<string[]>([])
  const firstAudioMs = useRef<number | null>(null) // tap -> first sound the supervisor hears
  // field UX: background noise level between utterances, and whether a headset mic is in use
  const quiet = useRef(0)
  const headset = useRef(false)
  const [loud, setLoud] = useState(false)
  useEffect(() => {
    navigator.mediaDevices?.enumerateDevices?.().then((ds) => {
      headset.current = ds.some((d) => d.kind === 'audioinput' && /bluetooth|headset|airpods|earphone|buds|hands-free/i.test(d.label))
    }).catch(() => {})
  }, [status])
  const toolTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined) // NEXT_PHASE 4.1: no dead air
  const [tools, setTools] = useState<ToolRow[]>([])
  const [latency, setLatency] = useState<number | null>(null)
  const [lats, setLats] = useState<number[]>([])
  const [level, setLevel] = useState(0)
  const [speaking, setSpeaking] = useState(false)
  const [agentPlaying, setAgentPlaying] = useState(false)
  const [ptt, setPtt] = useState(params.get('ptt') === '1')
  const [lang, setLang] = useState('hi')
  const [camera, setCamera] = useState<null | 'challan' | 'truck'>(null)
  const [typing, setTyping] = useState(false)
  const [text, setText] = useState('')
  const [online, setOnline] = useState(navigator.onLine)
  const [queued, setQueued] = useState(0) // offline entries not yet uploaded
  const [forceOffline, setForceOffline] = useState(false)
  const countQueue = useCallback(async () => { try { setQueued((await listEntries()).filter((e) => ['queued', 'uploading', 'failed'].includes(e.status)).length) } catch { /* no IndexedDB */ } }, [])
  const client = useRef<LiveClient | null>(null)
  const ids = useRef(1)
  const scroller = useRef<HTMLDivElement>(null)
  const prevDraft = useRef<Card | null>(null)

  // ADK streams partial chunks, then one final event with the full text (verified 2026-11-29).
  const push = useCallback((role: Bubble['role'], t: string, partial: boolean) => {
    setBubbles((bs) => {
      const last = bs[bs.length - 1]
      if (last && last.role === role && last.live) {
        return [...bs.slice(0, -1), { ...last, text: partial ? last.text + t : t, live: partial }]
      }
      return [...bs, { id: ids.current++, role, text: t, live: partial }]
    })
  }, [])

  const closeBubbles = useCallback(() => setBubbles((bs) => bs.map((b) => (b.live ? { ...b, live: false } : b))), [])

  const onMessage = useCallback((m: LiveMsg) => {
    switch (m.type) {
      case 'status':
        if (m.state === 'ready' && firstAudioMs.current != null) { client.current?.json({ type: 'turn_metric', first_audio_ms: firstAudioMs.current, source: 'greeting_clip' }); firstAudioMs.current = null }
        if (m.site) { setSiteInfo({ name: m.site.name, language: m.site.language, supervisor: m.site.supervisor }); setLang(m.site.language) }
        break
      case 'transcript':
        push(m.role, m.text, m.partial)
        if (m.role === 'user') {
          setLang((l) => detectLang(m.text, l))
          if (!m.partial && /\bphoto\s*(le\s*lo|lo|lijiye|edu|edunga|take)\b|फोटो/i.test(m.text)) setCamera('challan') // F7
        }
        break
      case 'interrupted':
      case 'turn_complete':
        closeBubbles()
        break
      case 'tool_start':
        clearTimeout(toolTimer.current)
        toolTimer.current = setTimeout(() => feedback('working'), 700) // a quiet tick only if the check takes > 0.7 s
        break
      case 'tool': {
        clearTimeout(toolTimer.current)
        const r = m.result ?? {}
        setTools((ts) => [{ id: ids.current++, name: m.name, ms: m.latency_ms, ok: r.ok !== false,
          note: r.next_action ?? r.code ?? (r.grn_no ? `GRN ${r.grn_no}` : undefined) }, ...ts].slice(0, 6))
        if (m.name === 'match_delivery') {
          if (r.next_action === 'BLOCK') { feedback('blocked'); setCard({ kind: 'blocked', readback: r.readback, exceptions: r.exceptions, original_grn: r.original_grn }) }
          else if (r.next_action === 'CLARIFY') feedback('clarify')
        }
        break
      }
      case 'basket':
        setBasket(m.basket ?? [])
        break
      case 'draft': {
        const c: Card = { kind: m.kind ?? 'delivery', draft_id: m.draft_id, readback: m.readback, next_action: m.next_action,
          exceptions: m.exceptions ?? [], previous: prevDraft.current?.kind === 'delivery' ? prevDraft.current.readback : undefined }
        prevDraft.current = c
        setCard(c)
        break
      }
      case 'await_confirm':
        setAwaitIds(m.draft_ids ?? [])
        if ((m.draft_ids ?? []).length) { feedback('your_turn'); client.current?.boostMic() }
        break
      case 'posted':
        setAwaitIds([])
        setBasket([])
        setCard((c) => ({ ...(c ?? { kind: 'delivery', readback: {} }), kind: c?.kind === 'attendance' || c?.kind === 'expense' || c?.kind === 'issue' ? c.kind : 'posted', posted: m, postedAt: Date.now() }))
        prevDraft.current = null
        feedback(m.pending_exceptions?.length ? 'pending' : 'posted')
        break
      case 'reversed':
        setCard((c) => (c ? { ...c, kind: 'reversed', reversed: m } : c))
        feedback('undo')
        break
      case 'cleared':
        setAwaitIds([])
        setCard(null); prevDraft.current = null; setBasket([])
        break
      case 'approval':
        setCard((c) => (c && c.posted?.delivery_id === m.delivery_id ? { ...c, approval: m } : c))
        feedback(m.decision === 'approved' ? 'posted' : 'blocked')
        break
      case 'error':
        setBubbles((bs) => [...bs, { id: ids.current++, role: 'system', text: `⚠ ${m.message ?? m.code}`, live: false }])
        break
      case 'notice':
        setNotice(m.message)
        break
      case 'ended':
        setAwaitIds([])
        setNotice(m.message)
        setStatus('idle')
        setBubbles((bs) => [...bs, { id: ids.current++, role: 'system', text: `⛔ ${m.message}`, live: false }])
        setTimeout(refreshUsage, 1500)
        break
    }
  }, [push, closeBubbles])

  useEffect(() => { scroller.current?.scrollTo({ top: 1e9, behavior: 'smooth' }) }, [bubbles])
  // warm the server's greeting cache so the first tap plays it instantly (one TTS call per text per day)
  useEffect(() => { if (navigator.onLine) fetch('/api/greeting', { headers: { Authorization: `Bearer ${getSession()?.token ?? ''}` } }).catch(() => {}) }, [])
  useEffect(() => {
    const sync = () => syncAll(countQueue).then((n) => { countQueue(); if (n) setNotice(`${n} offline entr${n > 1 ? 'ies' : 'y'} uploaded · confirm them with Munshi`) }).catch(() => {})
    const on = () => { setOnline(true); setForceOffline(false); sync() }, off = () => setOnline(false)
    countQueue(); if (navigator.onLine) sync()
    window.addEventListener('online', on); window.addEventListener('offline', off)
    return () => { window.removeEventListener('online', on); window.removeEventListener('offline', off); client.current?.stop() }
  }, [])

  // Instant greeting (NEXT_PHASE 4.2): play a cached TTS clip on tap while the Live session warms up (4-5 s cold).
  async function playGreeting(t0: number): Promise<boolean> {
    const ctl = new AbortController()
    const timer = setTimeout(() => ctl.abort(), 1500) // too slow: let the model greet instead (never both)
    try {
      const r = await fetch('/api/greeting', { signal: ctl.signal, headers: { Authorization: `Bearer ${getSession()?.token ?? ''}` } })
      if (!r.ok) return false
      const text = decodeURIComponent(r.headers.get('X-Greeting-Text') ?? '')
      const blob = await r.blob()
      clearTimeout(timer)
      const audio = new Audio(URL.createObjectURL(blob))
      audio.onplaying = () => { firstAudioMs.current = Math.round(performance.now() - t0) }
      await audio.play()
      if (text) setBubbles((bs) => [...bs, { id: ids.current++, role: 'agent', text, live: false }])
      return true
    } catch { return false } finally { clearTimeout(timer) }
  }

  async function start(mic = true) {
    const t0 = performance.now()
    const greeted = mic && navigator.onLine ? await playGreeting(t0) : false
    const c = new LiveClient({
      onMessage, onStatus: setStatus,
      onLevel: (rms, sp) => {
        setLevel(rms); setSpeaking(sp)
        if (!sp) { quiet.current = quiet.current * 0.97 + rms * 0.03; if (quiet.current > 0.045 && !headset.current) setLoud(true) }
      },
      onLatency: (ms) => { setLatency(ms); setLats((l) => [...l, ms].slice(-50)) },
      onPlaying: setAgentPlaying,
    })
    client.current = c
    try {
      setNotice(null)
      await c.start({ site, ptt, mic, greet: !greeted })
      navigator.geolocation?.getCurrentPosition((p) => c.json({ type: 'geo', lat: p.coords.latitude, lng: p.coords.longitude, acc: p.coords.accuracy }), () => {}, { timeout: 8000 })
    } catch (e) {
      setStatus('error')
      setBubbles((bs) => [...bs, { id: ids.current++, role: 'system', text: `⚠ Mic: ${(e as Error).message}. Type instead ⌨`, live: false }])
      setTyping(true)
    }
  }

  async function stop() { await client.current?.stop(); client.current = null; setStatus('idle'); setTimeout(refreshUsage, 1500) }

  async function onPhoto(blob: Blob, kind: 'challan' | 'truck') {
    setCamera(null)
    const pid = await uploadPhoto(blob, kind)
    setBubbles((bs) => [...bs, { id: ids.current++, role: 'system', text: `📷 ${kind} photo sent (${pid})`, live: false }])
    client.current?.json({ type: 'photo', photo_id: pid, kind })
  }

  const live = status === 'ready' || status === 'reconnecting'
  const t = T[(lang as keyof typeof T)] ?? T.hi
  const sorted = [...lats].sort((a, b) => a - b)
  const p50 = sorted.length ? sorted[Math.floor((sorted.length - 1) / 2)] : null

  return (
    <div className="mx-auto flex h-full max-w-md flex-col bg-paper">
      {/* header */}
      <header className="bg-ink px-4 pb-3 pt-[max(0.75rem,env(safe-area-inset-top))] text-white">
        <div className="flex items-center justify-between">
          <div className="min-w-0">
            <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-saffron">AI Munshi</div>
            <div className="truncate text-lg font-bold">{siteInfo?.name ?? (site === 'MAA-C' ? 'Tower C · Chennai' : 'Tower B · Pune')}</div>
            <button disabled={live} onClick={logout} className="text-xs text-white/70 underline-offset-2 hover:underline disabled:no-underline">👷 {me.name} · log out</button>
          </div>
          <div className={`h-3 w-3 shrink-0 rounded-full ${status === 'ready' ? 'bg-ok' : status === 'reconnecting' || status === 'connecting' ? 'bg-warn animate-pulse' : status === 'error' ? 'bg-bad' : 'bg-white/30'}`} title={status} />
        </div>
        <div className="mt-2 flex items-center gap-2 text-sm font-semibold">
          <span className="rounded-full bg-saffron/20 px-3 py-1 text-saffron">{LANG_LABEL[lang] ?? lang}</span>
          <span className={`tabular rounded-full px-3 py-1 ${latencyTone(latency)}`}>Response {fmtMs(latency)}</span>
          {p50 != null && <span className="tabular text-xs text-white/60">p50 {fmtMs(p50)} · n={lats.length}</span>}
          {usage?.enabled && <span className={`ml-auto rounded-full px-2.5 py-1 text-xs ${usage.minutes_left < 3 ? 'bg-bad' : 'bg-white/10'}`} title="AI voice minutes left today">⏳ {usage.minutes_left}/{usage.limits.minutes_per_day} min</span>}
          {ptt && <span className="rounded bg-white/10 px-2 py-0.5 text-xs">PTT</span>}
        </div>
        {status === 'reconnecting' && <div className="mt-2 rounded bg-warn px-3 py-1 text-sm">Reconnecting… / जुड़ रहा है…</div>}
        {!online && <div className="mt-2 rounded bg-bad px-3 py-1 text-sm">Offline: no network</div>}
        {queued > 0 && <div className="mt-2 rounded bg-warn px-3 py-1 text-sm font-semibold text-ink">📥 {queued} entr{queued > 1 ? 'ies' : 'y'} waiting to sync</div>}
        {online && !forceOffline && status === 'reconnecting' && <button onClick={() => setForceOffline(true)} className="mt-2 rounded bg-white/15 px-3 py-1 text-sm">Network weak? Record offline instead</button>}
        {notice && <div className="mt-2 rounded bg-warn px-3 py-1.5 text-sm">{notice}</div>}
        {loud && status === 'ready' && <div className="mt-2 rounded bg-white/15 px-3 py-1.5 text-sm">🔊 Very loud here: earphones help a lot, or turn on hold-to-talk. <button className="ml-1 underline" onClick={() => setLoud(false)}>OK</button></div>}
      </header>

      {/* transcript */}
      <div ref={scroller} className="flex-1 space-y-2 overflow-y-auto px-3 py-3">
        {(!online || forceOffline) && <OfflinePanel site={site} userId={me.id} onChange={countQueue} />}
        {bubbles.length === 0 && (
          <div className="mt-10 text-center text-muted">
            <div className="text-4xl">🎙</div>
            <div className="mt-2 text-lg font-semibold text-ink">{live ? t.listening : t.tap}</div>
            <div className="mt-1 text-sm">"Ambuja ka truck aaya, 380 bag, challan 4417"</div>
          </div>
        )}
        {bubbles.map((b) => (
          <div key={b.id} className={`slide-in flex ${b.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            <div className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-[17px] leading-snug shadow-sm ${
              b.role === 'user' ? 'rounded-br-md bg-card text-ink' : b.role === 'agent' ? 'rounded-bl-md bg-ink text-white' : 'bg-transparent text-sm text-muted shadow-none'} ${b.live ? 'opacity-70' : ''}`}>
              {b.text}
            </div>
          </div>
        ))}
        {basket.length > 1 && (
          <div className="slide-in rounded-2xl border-2 border-dashed border-saffron bg-saffron/5 p-3">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-sm font-bold uppercase tracking-wide text-saffron-d">🧺 {basket.length} entries waiting</span>
              <button className="rounded-lg bg-ink px-3 py-2 text-sm font-bold text-white" onClick={() => client.current?.json({ type: 'confirm_tap', draft_ids: basket.map((b) => b.draft_id) })}>Confirm all ✓</button>
            </div>
            {basket.map((b) => (
              <div key={b.draft_id} className="flex justify-between border-t border-saffron/20 py-1.5 text-[15px]">
                <span><b>{b.vendor?.split(' ')[0]}</b> · {b.lines.map((l: any) => `${l.qty} ${l.uom} ${l.item ?? ''}`).join(' + ')}</span>
                <span className="tabular text-muted">#{b.challan_no}</span>
              </div>
            ))}
          </div>
        )}
        {card && <ReadbackCard card={card} onConfirm={(id) => client.current?.json({ type: 'confirm_tap', draft_id: id })}
          onUndo={() => client.current?.sendText('Last entry undo karo')} onClose={() => setCard(null)} />}
        {tools.length > 0 && (
          <div className="rounded-xl border border-line bg-card/70 px-3 py-2 font-mono text-xs">
            {tools.map((r) => (
              <div key={r.id} className="flex justify-between py-0.5">
                <span className={r.ok ? 'text-ok' : 'text-bad'}>{r.ok ? '✓' : '!'} {r.name}{r.note ? ` · ${r.note}` : ''}</span>
                <span className="tabular text-muted">{fmtMs(r.ms)}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* typed input */}
      {typing && (
        <form className="flex gap-2 border-t border-line bg-card px-3 py-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) { client.current?.sendText(text); push('user', text, false); setText('') } }}>
          <input className="flex-1 rounded-lg border border-line px-3 py-2 text-base" value={text} onChange={(e) => setText(e.target.value)} placeholder={t.type} />
          <button className="rounded-lg bg-ink px-4 font-semibold text-white">↵</button>
        </form>
      )}

      {/* controls */}
      <footer className="flex items-center justify-between gap-3 bg-card px-5 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3 shadow-[0_-4px_20px_rgba(11,27,58,.08)]">
        <div className="flex flex-col gap-2">
          <button className="h-12 w-12 rounded-full border border-line text-xl" onClick={() => setTyping((v) => !v)} aria-label="keyboard">⌨</button>
          <button disabled={live} className={`h-9 rounded-full border px-2 text-xs font-semibold ${ptt ? 'border-ink bg-ink text-white' : 'border-line text-muted'} disabled:opacity-40`} onClick={() => setPtt((v) => !v)}>PTT</button>
        </div>
        <div className="relative flex flex-col items-center">
          <button
            aria-label="microphone"
            className={`grid h-24 w-24 place-items-center rounded-full text-4xl text-white transition ${live ? 'bg-saffron mic-live' : 'bg-ink'} ${agentPlaying ? 'ring-4 ring-ink/30' : ''}`}
            onClick={() => (!live ? start(true) : !ptt ? stop() : undefined)}
            onPointerDown={() => live && ptt && client.current?.pttDown()}
            onPointerUp={() => live && ptt && client.current?.pttUp()}
            style={live && speaking ? { transform: `scale(${1 + Math.min(level * 4, 0.12)})` } : undefined}
          >
            {live ? (ptt ? '✋' : '■') : '🎙'}
          </button>
          <span className="mt-1 text-xs text-muted">{live ? (ptt ? 'Hold to talk' : 'Tap to stop') : 'Start'}</span>
        </div>
        <div className="flex flex-col gap-2">
          <button disabled={!live} className="grid h-14 w-14 place-items-center rounded-full bg-ink text-2xl text-white disabled:opacity-40" onClick={() => setCamera('challan')} aria-label={t.photo}>📷</button>
          <button disabled={!live} className="h-9 rounded-full border border-line px-2 text-xs font-semibold text-muted disabled:opacity-40" onClick={() => setCamera('truck')}>🚚 Truck</button>
        </div>
      </footer>
      {live && awaitIds.length > 0 && !camera && (
        <ConfirmOverlay lang={siteInfo?.language ?? (site === 'MAA-C' ? 'ta' : 'hi')} count={awaitIds.length}
          summary={card?.readback?.vendor ? `${card.readback.vendor} · ${(card.readback.lines ?? [card.readback]).map((l: any) => `${l.qty} ${l.uom}`).join(' + ')} · challan ${card.readback.challan_no ?? ''}` : card?.readback?.total != null ? `${card.readback.total} present` : card?.readback?.amount != null ? `₹${card.readback.amount}` : card?.readback?.to ? `${card.readback.qty} ${card.readback.uom} ${card.readback.item} → ${card.readback.to}` : ''}
          onYes={() => { client.current?.json({ type: 'confirm_tap', draft_ids: awaitIds }); setAwaitIds([]) }}
          onNo={() => { client.current?.json({ type: 'reject_tap' }); setAwaitIds([]) }} />
      )}
      {camera && <CameraOverlay kind={camera} auto={true} onCapture={onPhoto} onClose={() => setCamera(null)} />}
    </div>
  )
}
