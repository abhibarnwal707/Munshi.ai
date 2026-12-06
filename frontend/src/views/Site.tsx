import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { CameraOverlay } from '../components/Camera'
import { OfflinePanel } from '../components/OfflinePanel'
import { listEntries, syncAll } from '../lib/offline'
import { ReadbackCard, type Card } from '../components/ReadbackCard'
import { api, uploadPhoto, fmtMs } from '../lib/api'
import { Button, Icon, Notice, Pill, Wordmark, type IconName } from '../components/ui'
import { getSession, logout } from '../lib/auth'
import { feedback } from '../lib/feedback'
import { LiveClient, type LiveMsg, type Status } from '../lib/live'

type Bubble = { id: number; role: 'user' | 'agent' | 'system'; text: string; live: boolean }
type ToolRow = { id: number; name: string; ms: number; ok: boolean; note?: string }

const LANG_LABEL: Record<string, string> = { hi: 'Hinglish', ta: 'Tanglish', en: 'English' }
const TOOL_LABEL: Record<string, string> = {
  read_challan: 'Read the challan photo', read_truck_plate: 'Read the truck plate', match_delivery: 'Checked against the PO',
  prepare_entry: 'Drafted the entry', commit_entry: 'Saved the entry', mark_attendance: 'Drafted attendance', log_expense: 'Drafted petty cash',
  undo_last: 'Undid the last entry', check_approval: 'Checked the PM decision', explain_policy: 'Looked up the contract', issue_material: 'Drafted material issue',
}
const NEXT_LABEL: Record<string, string> = {
  PROCEED: 'all checks passed', CLARIFY: 'needs one more detail', BLOCK: 'blocked', POST_WITH_APPROVAL: 'needs PM approval', ESCALATE: 'sent to PM',
}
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
  const toolTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined) // no dead air while a check runs
  const [tools, setTools] = useState<ToolRow[]>([])
  const [latency, setLatency] = useState<number | null>(null)
  const [lats, setLats] = useState<number[]>([])
  const [level, setLevel] = useState(0)
  const [speaking, setSpeaking] = useState(false)
  const [agentPlaying, setAgentPlaying] = useState(false)
  const [ptt, setPttRaw] = useState(() => params.get('ptt') === '1'
    || (typeof matchMedia !== 'undefined' && !matchMedia('(pointer: coarse)').matches && localStorage.getItem('munshi.ptt') !== '0'))
  const setPtt = (f: (v: boolean) => boolean) => setPttRaw((v) => { const n = f(v); localStorage.setItem('munshi.ptt', n ? '1' : '0'); return n })
  const [lang, setLang] = useState('hi')
  const [paused, setPaused] = useState<null | 'away' | 'manual'>(null)
  const [held, setHeld] = useState(false) // hold-to-talk: true only while Space / the mic button is held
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
        if (m.state === 'ready' && pendingPhoto.current) { const ph = pendingPhoto.current; pendingPhoto.current = null; client.current?.json({ type: 'photo', photo_id: ph.pid, kind: ph.kind }) }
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
        setBubbles((bs) => [...bs, { id: ids.current++, role: 'system', text: `Problem: ${m.message ?? m.code}`, live: false }])
        break
      case 'notice':
        setNotice(m.message)
        break
      case 'ended':
        setAwaitIds([])
        setNotice(m.message)
        setStatus('idle')
        setBubbles((bs) => [...bs, { id: ids.current++, role: 'system', text: `Session ended: ${m.message}`, live: false }])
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

  // Instant greeting: play a cached TTS clip on tap while the Live session warms up (4-5 s cold).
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
      setBubbles((bs) => [...bs, { id: ids.current++, role: 'system', text: `Microphone not available (${(e as Error).message}). You can type instead.`, live: false }])
      setTyping(true)
    }
  }

  async function stop() { await client.current?.stop(); client.current = null; setStatus('idle'); setTimeout(refreshUsage, 1500) }

  const pendingPhoto = useRef<{ pid: string; kind: 'challan' | 'truck' } | null>(null)
  async function onPhoto(blob: Blob, kind: 'challan' | 'truck') {
    setCamera(null)
    const pid = await uploadPhoto(blob, kind)
    const label = kind === 'truck' ? 'Truck plate' : 'Challan'
    if (client.current && (status === 'ready' || status === 'reconnecting')) {
      client.current.json({ type: 'photo', photo_id: pid, kind })
      setBubbles((bs) => [...bs, { id: ids.current++, role: 'system', text: `${label} photo sent`, live: false }])
    } else {
      pendingPhoto.current = { pid, kind }
      setBubbles((bs) => [...bs, { id: ids.current++, role: 'system', text: `${label} photo ready. Munshi will read it when you start.`, live: false }])
    }
  }

  const live = status === 'ready' || status === 'reconnecting'
  const t = T[(lang as keyof typeof T)] ?? T.hi
  const sorted = [...lats].sort((a, b) => a - b)
  const p50 = sorted.length ? sorted[Math.floor((sorted.length - 1) / 2)] : null

  const listening = live && !paused && (!ptt || held)
  const statusWord = paused && live ? 'Paused' : live && ptt && !held ? 'Ready' : status === 'ready' ? 'Live' : status === 'connecting' ? 'Connecting' : status === 'reconnecting' ? 'Reconnecting' : status === 'error' ? 'Problem' : 'Not started'
  const statusDot = paused && live ? 'bg-steel' : live && ptt && !held ? 'bg-positive' : status === 'ready' ? 'bg-signal blink' : status === 'connecting' || status === 'reconnecting' ? 'bg-amber blink' : status === 'error' ? 'bg-negative' : 'bg-steel'
  const latTone = latency == null ? 'text-muted' : latency < 1000 ? 'text-positive' : latency <= 1500 ? 'text-warning' : 'text-negative'
  const micLabel = status === 'connecting' ? 'Connecting…' : live ? (paused ? 'Paused · not listening' : ptt ? (held ? 'Listening… release to send' : 'Hold Space to talk') : 'Listening') : 'Start'
  const siteName = siteInfo?.name ?? (site === 'MAA-C' ? 'Tower C · Chennai' : 'Tower B · Pune')

  // desktop side panel: what is due today and the latest receipts, refreshed when an entry changes
  const [siteState, setSiteState] = useState<any>(null)
  useEffect(() => { api(`/api/console/state?site=${site}`).then(setSiteState).catch(() => {}) }, [site, card?.kind, card?.approval])

  // Listening pauses when the supervisor leaves this tab or window (or presses Pause / M), so nothing said
  // elsewhere becomes an entry. It resumes on return, unless it was paused by hand.
  const setMute = (why: null | 'away' | 'manual') => {
    setPaused(why)
    if (client.current) {
      client.current.muted = why != null
      if (why != null && ptt) { client.current.pttUp(); setHeld(false) }
    }
  }
  useEffect(() => {
    if (!live) { if (paused) setPaused(null); return }
    const away = () => { if (paused !== 'manual') setMute('away') }
    const back = () => { if (document.visibilityState === 'visible' && document.hasFocus() && paused === 'away') setMute(null) }
    const vis = () => (document.visibilityState === 'hidden' ? away() : back())
    window.addEventListener('blur', away); window.addEventListener('focus', back); document.addEventListener('visibilitychange', vis)
    return () => { window.removeEventListener('blur', away); window.removeEventListener('focus', back); document.removeEventListener('visibilitychange', vis) }
  })

  // desktop: Space starts, ends, or (hold-to-talk) holds the mic
  useEffect(() => {
    const typingIn = (e: KeyboardEvent) => e.target instanceof HTMLElement && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)
    const down = (e: KeyboardEvent) => {
      if (e.code === 'Escape' && live && !typingIn(e)) { e.preventDefault(); stop(); return }
      if (e.code === 'KeyM' && live && !typingIn(e) && !ptt) { e.preventDefault(); setMute(paused ? null : 'manual'); return }
      if (e.code === 'Space' && paused && !typingIn(e)) { e.preventDefault(); return }
      if (e.code !== 'Space' || typingIn(e) || e.repeat) return
      e.preventDefault()
      if (!live) start(true); else if (ptt) { client.current?.pttDown(); setHeld(true) } else stop()
    }
    const up = (e: KeyboardEvent) => { if (e.code === 'Space' && !typingIn(e) && live && ptt) { e.preventDefault(); client.current?.pttUp(); setHeld(false) } }
    window.addEventListener('keydown', down); window.addEventListener('keyup', up)
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up) }
  })

  // laptops: pick the challan from a file instead of a webcam auto-snap
  const touch = typeof matchMedia !== 'undefined' && matchMedia('(pointer: coarse)').matches
  const filePick = useRef<HTMLInputElement>(null)
  const [fileKind, setFileKind] = useState<'challan' | 'truck'>('challan')
  const pickPhoto = (kind: 'challan' | 'truck') => { if (touch) { setCamera(kind); return } setFileKind(kind); filePick.current?.click() }

  const notices = ((paused && live) || status === 'reconnecting' || !online || queued > 0 || notice || (loud && status === 'ready')) && (
    <div className="space-y-2">
      {paused && live && <Notice tone="neutral" icon="mic"
        action={<button className="text-[13px] font-semibold underline" onClick={() => setMute(null)}>Resume</button>}>
        {paused === 'away' ? 'Paused while you were away. Munshi is not listening.' : 'Paused. Munshi is not listening.'}</Notice>}
      {status === 'reconnecting' && <Notice tone="warning" icon="refresh"
        action={online && !forceOffline ? <button onClick={() => setForceOffline(true)} className="text-[13px] font-semibold underline">Record offline</button> : undefined}>
        Reconnecting…</Notice>}
      {!online && <Notice tone="negative" icon="wifiOff">Offline. Entries are kept on this device.</Notice>}
      {queued > 0 && <Notice tone="warning" icon="inbox">{queued} waiting to upload</Notice>}
      {notice && <Notice icon="info" action={<button onClick={() => setNotice(null)} aria-label="Dismiss"><Icon name="x" size={16} /></button>}>{notice}</Notice>}
      {loud && status === 'ready' && <Notice icon="volume" action={<button className="text-[13px] font-semibold underline" onClick={() => setLoud(false)}>OK</button>}>Very loud. Try earphones or hold-to-talk.</Notice>}
    </div>
  )

  const entry = (
    <>
      {basket.length > 1 && (
        <div className="slide-in cut-br overflow-hidden bg-surface">
          <div className="p-4">
            <div className="mb-2 flex items-center justify-between gap-3">
              <span className="text-[15px] font-semibold">{basket.length} entries to confirm</span>
              <Button variant="primary" size="md" icon="check" onClick={() => client.current?.json({ type: 'confirm_tap', draft_ids: basket.map((b) => b.draft_id) })}>Confirm all</Button>
            </div>
            {basket.map((b) => (
              <div key={b.draft_id} className="flex justify-between gap-3 border-t border-rule py-2 text-[15px]">
                <span className="min-w-0"><b className="font-semibold">{b.vendor?.split(' ')[0]}</b> · {b.lines.map((l: any) => `${l.qty} ${l.uom} ${l.item ?? ''}`).join(' + ')}</span>
                <span className="tabular shrink-0 text-muted">#{b.challan_no}</span>
              </div>
            ))}
          </div>
        </div>
      )}
      {card && <ReadbackCard card={card} awaiting={live && !!card.draft_id && !card.posted && awaitIds.length > 0}
        onConfirm={(id) => { client.current?.json({ type: 'confirm_tap', draft_ids: awaitIds.length ? awaitIds : [id] }); setAwaitIds([]) }}
        onReject={() => { client.current?.json({ type: 'reject_tap' }); setAwaitIds([]) }}
        onUndo={() => client.current?.sendText('Last entry undo karo')} onClose={() => setCard(null)} />}
    </>
  )

  const checks = tools.length > 0 && (
    <div className="bg-surface px-4 py-3">
      <div className="spec mb-1.5">Checks</div>
      {tools.map((r) => (
        <div key={r.id} className="flex items-center gap-2 py-1 text-[14px]">
          <Icon name={r.ok ? 'check' : 'alert'} size={16} className={r.ok ? 'text-positive' : 'text-negative'} />
          <span className="min-w-0 flex-1 truncate">{TOOL_LABEL[r.name] ?? r.name.replace(/_/g, ' ')}{r.note ? <span className="text-muted"> · {NEXT_LABEL[r.note] ?? r.note}</span> : ''}</span>
          <span className="tabular text-[13px] text-muted">{fmtMs(r.ms)}</span>
        </div>
      ))}
    </div>
  )

  const micButton = (big: boolean) => (
    <button
      aria-label={micLabel}
      className={`grid place-items-center rounded-full text-white transition ${big ? 'h-[104px] w-[104px]' : 'h-[84px] w-[84px]'} ${listening ? 'bg-signal mic-live' : live ? (paused ? 'bg-steel' : 'bg-ink hover:bg-ink-2') : 'bg-ink hover:bg-ink-2'} ${agentPlaying ? 'ring-4 ring-steel/40' : ''}`}
      onClick={() => (!live ? start(true) : !ptt ? stop() : undefined)}
      onPointerDown={() => { if (live && ptt && !paused) { client.current?.pttDown(); setHeld(true) } }}
      onPointerUp={() => { if (live && ptt && held) { client.current?.pttUp(); setHeld(false) } }}
      onPointerLeave={() => { if (live && ptt && held) { client.current?.pttUp(); setHeld(false) } }}
      style={listening && speaking ? { transform: `scale(${1 + Math.min(level * 4, 0.12)})` } : undefined}
    >
      <Icon name={live && !ptt ? 'stop' : 'mic'} size={big ? 40 : 34} stroke={2} />
    </button>
  )
  const pttSwitch = (
    <label className={`flex items-center gap-2 text-[13px] ${live ? 'text-steel' : 'text-ink-2'}`} title={live ? 'Change before starting' : 'For very loud sites'}>
      <button role="switch" aria-checked={ptt} disabled={live} onClick={() => setPtt((v) => !v)}
        className={`relative h-5 w-9 rounded-full transition-colors ${ptt ? 'bg-ink' : 'bg-control'} disabled:opacity-50`}>
        <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white transition-[left] ${ptt ? 'left-[18px]' : 'left-0.5'}`} />
      </button>
      Hold-to-talk
    </label>
  )
  const typeForm = typing && (
    <form className="flex gap-2 border-t border-border bg-surface px-3 py-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) { client.current?.sendText(text); push('user', text, false); setText('') } }}>
      <input autoFocus className="h-11 flex-1 rounded-[3px] border border-control bg-surface px-3 text-base outline-none focus:border-ink" value={text} onChange={(e) => setText(e.target.value)} placeholder={t.type} aria-label="Type a message" />
      <Button variant="primary" size="md" icon="send" aria-label="Send" disabled={!text.trim()}>Send</Button>
    </form>
  )

  const conversation = (
    <div ref={scroller} className="min-h-0 flex-1 space-y-2.5 overflow-y-auto px-3 py-3 lg:px-6 lg:py-5">
      {(!online || forceOffline) && <OfflinePanel site={site} userId={me.id} onChange={countQueue} />}
      {bubbles.length === 0 && (online && !forceOffline) && (
        <div className="flex h-full flex-col items-center justify-center py-8 text-center">
          <p className="text-[24px] font-semibold tracking-[-0.01em] lg:text-[30px]">{live ? t.listening : 'Say the delivery in one go'}</p>
          <p className="mt-2 max-w-md text-[16px] text-muted lg:text-[18px]">“Ambuja ka truck aaya, 380 bag cement, challan 4417”</p>
          <div className="mt-6 flex items-center gap-2 text-[13px] text-ink-2">
            {([['mic', 'Speak'], ['camera', 'Snap challan'], ['check', 'Say “haan”']] as [IconName, string][]).map(([ic, l], i) => (
              <span key={l} className="flex items-center gap-2">{i > 0 && <Icon name="chevron" size={14} className="text-steel" />}<span className="flex items-center gap-1.5 bg-surface px-3 py-1.5"><Icon name={ic} size={15} />{l}</span></span>
            ))}
          </div>
          {!live && <p className="mt-6 hidden text-[13px] text-muted lg:block">Press <kbd className="rounded-[3px] border border-control bg-surface px-1.5 py-0.5 font-sans text-[12px] font-semibold">Space</kbd> or click Start</p>}
        </div>
      )}
      {bubbles.map((b) => b.role === 'system' ? (
        <div key={b.id} className="slide-in py-0.5 text-center text-[13px] text-muted">{b.text}</div>
      ) : (
        <div key={b.id} className={`slide-in flex ${b.role === 'user' ? 'justify-end' : 'justify-start'}`}>
          <div className={`max-w-[86%] px-4 py-2.5 text-[17px] leading-snug lg:max-w-[70%] ${b.role === 'user' ? 'rounded-[14px] rounded-br-[3px] bg-surface text-ink' : 'rounded-[14px] rounded-bl-[3px] bg-ink text-white'} ${b.live ? 'opacity-60' : ''}`}>
            {b.text}
          </div>
        </div>
      ))}
      <div className="space-y-2.5 lg:hidden">{entry}{checks}</div>
    </div>
  )

  return (
    <div className="flex h-full flex-col bg-ground">
      {/* top bar */}
      <header className="bg-surface pt-[env(safe-area-inset-top)]">
        <div className="mx-auto flex max-w-md items-center gap-3 px-4 py-3 lg:max-w-none lg:px-6">
          <Wordmark />
          <div className="ml-2 hidden min-w-0 border-l border-control pl-4 lg:block">
            <h1 className="truncate text-[17px] font-semibold leading-tight">{siteName}</h1>
            <div className="text-[13px] text-muted">{me.name}</div>
          </div>
          <div className="ml-auto flex items-center gap-4 text-[13px]">
            <span className="hidden items-center gap-3 text-muted lg:flex">
              <span>{LANG_LABEL[lang] ?? lang}</span>
              <span className="tabular">Reply <b className={`font-semibold ${latTone}`}>{fmtMs(latency)}</b>{p50 != null && <> · median {fmtMs(p50)}</>}</span>
              {usage?.enabled && <span className={`tabular ${usage.minutes_left < 3 ? 'font-semibold text-negative' : ''}`}>{usage.minutes_left}/{usage.limits.minutes_per_day} min</span>}
            </span>
            <span className="flex items-center gap-1.5 font-semibold"><span className={`h-2 w-2 rounded-full ${statusDot}`} />{statusWord}</span>
            <button disabled={live} onClick={logout} className="press grid h-9 w-9 place-items-center rounded-[3px] text-muted hover:bg-raised disabled:opacity-30" aria-label="Log out" title={live ? 'End the session to log out' : 'Log out'}>
              <Icon name="logout" size={18} />
            </button>
          </div>
        </div>
        <div className="mx-auto max-w-md px-4 pb-3 lg:hidden">
          <h1 className="truncate text-[19px] font-semibold leading-tight">{siteName}</h1>
          <div className="mt-0.5 flex gap-3 text-[13px] text-muted"><span>{LANG_LABEL[lang] ?? lang}</span><span className="tabular">Reply <b className={`font-semibold ${latTone}`}>{fmtMs(latency)}</b></span>{usage?.enabled && <span className="tabular">{usage.minutes_left}/{usage.limits.minutes_per_day} min</span>}</div>
        </div>
      </header>
      <div className="hazard h-1.5 shrink-0" aria-hidden="true" />

      {/* phone: one column. desktop: conversation | entry + controls */}
      <div className="mx-auto flex min-h-0 w-full max-w-md flex-1 flex-col lg:grid lg:max-w-none lg:grid-cols-[minmax(0,1fr)_440px] lg:gap-4 lg:p-4">
        <section className="flex min-h-0 flex-1 flex-col lg:bg-surface/40" aria-label="Conversation">
          {notices && <div className="px-3 pt-3 lg:px-6">{notices}</div>}
          {conversation}
          <div className="lg:hidden">{typeForm}</div>
        </section>

        <aside className="hidden min-h-0 flex-col gap-3 lg:flex" aria-label="Current entry">
          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto">
            {card || basket.length > 1 ? entry : (
              <div className="cut-br bg-surface px-5 py-4">
                <div className="spec">Current entry</div>
                <p className="mt-1 text-[15px] text-muted">The read-back appears here.</p>
              </div>
            )}
            {checks}
            {(siteState?.plan ?? []).length > 0 && (
              <section className="bg-surface px-5 py-4">
                <div className="flex items-baseline justify-between"><h2 className="text-[15px] font-semibold">Due today</h2><span className="text-[12px] text-muted">received of due</span></div>
                {siteState.plan.map((p: any) => (
                  <div key={p.po_no + p.item} className="mt-2.5">
                    <div className="flex items-baseline justify-between gap-3 text-[14px]"><span className="truncate"><b className="font-semibold">{p.vendor.split(' ')[0]}</b> · {p.item}</span><span className="tabular shrink-0 text-muted">{p.received}/{p.due} {p.uom}</span></div>
                    <div className="mt-1 h-1.5 bg-raised"><div className={`h-full ${p.status === 'fulfilled' ? (p.received < p.due ? 'bg-amber' : 'bg-ink') : 'bg-steel/50'}`} style={{ width: `${Math.min(100, (p.received / Math.max(p.due, 1)) * 100)}%` }} /></div>
                  </div>
                ))}
              </section>
            )}
            {(siteState?.grns ?? []).length > 0 && (
              <section className="bg-surface px-5 py-4">
                <h2 className="text-[15px] font-semibold">Recent receipts</h2>
                {siteState.grns.slice(0, 4).map((g: any) => (
                  <div key={g.grn_id} className={`flex items-center gap-3 border-t border-rule py-2 text-[14px] first-of-type:mt-2 ${g.status === 'reversed' ? 'text-muted line-through' : ''}`}>
                    <span className="tabular w-12 font-semibold">#{g.grn_no}</span>
                    <span className="min-w-0 flex-1 truncate">{g.vendor.split(' ')[0]} · {g.lines.map((l: any) => `${l.qty} ${l.uom}`).join(' + ')}</span>
                    {g.approval_status === 'pending' ? <Pill tone="warning">PM</Pill> : g.approval_status === 'rejected' ? <Pill tone="negative">Hold</Pill> : <Icon name="check" size={16} className="text-positive" />}
                  </div>
                ))}
              </section>
            )}
          </div>
          <div className="bg-surface">
            {typeForm}
            <div className="flex items-center gap-5 p-5">
              {micButton(true)}
              <div className="min-w-0 flex-1">
                <div className="text-[17px] font-semibold">{micLabel}</div>
                <div className="text-[13px] text-muted">{live ? (ptt ? 'Only hears you while Space is held · Esc ends' : 'M pauses · Esc ends') : 'or press Space'}</div>
                <div className="mt-3 flex flex-wrap gap-2">
                  <Button size="sm" icon="keyboard" onClick={() => setTyping((v) => !v)} className={typing ? 'border-ink' : ''}>Type</Button>
                  <Button size="sm" icon="file" onClick={() => pickPhoto('challan')}>Upload challan</Button>
                  <Button size="sm" icon="truck" onClick={() => pickPhoto('truck')}>Truck photo</Button>
                  {live && !ptt && <Button size="sm" icon={paused ? 'mic' : 'stop'} onClick={() => setMute(paused ? null : 'manual')}>{paused ? 'Resume' : 'Pause'}</Button>}
                  {live && <Button size="sm" variant="danger" icon="stop" onClick={() => stop()}>End</Button>}
                </div>
              </div>
            </div>
            <div className="border-t border-rule px-5 py-3">{pttSwitch}</div>
          </div>
        </aside>
      </div>

      {/* phone controls */}
      <footer className="mx-auto w-full max-w-md border-t border-border bg-surface px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3 lg:hidden">
        <div className="grid grid-cols-[1fr_auto_1fr] items-start gap-2">
          <button className={`press flex flex-col items-center gap-1 rounded-[3px] py-2 text-[13px] font-medium ${typing ? 'bg-raised text-ink' : 'text-ink-2 hover:bg-raised'}`} onClick={() => setTyping((v) => !v)} aria-pressed={typing}>
            <Icon name="keyboard" size={24} />Type
          </button>
          <div className="flex flex-col items-center">
            {micButton(false)}
            <span className="mt-1.5 text-[13px] font-semibold">{micLabel}</span>
          </div>
          <button className="press flex flex-col items-center gap-1 rounded-[3px] py-2 text-[13px] font-medium text-ink-2 hover:bg-raised" onClick={() => pickPhoto('challan')}>
            <Icon name="camera" size={24} />Challan
          </button>
        </div>
        <div className="mt-2 flex items-center justify-between border-t border-rule pt-2 text-[13px]">
          {live && ptt ? <button className="press flex items-center gap-1.5 rounded-[3px] px-2 py-1 font-semibold text-negative hover:bg-raised" onClick={() => stop()}><Icon name="stop" size={16} />End session</button> : pttSwitch}
          <button className="press flex items-center gap-1.5 rounded-[3px] px-2 py-1 font-medium text-ink-2 hover:bg-raised" onClick={() => pickPhoto('truck')}>
            <Icon name="truck" size={16} />Truck plate
          </button>
        </div>
      </footer>
      {camera && <CameraOverlay kind={camera} auto={touch} onCapture={onPhoto} onClose={() => setCamera(null)} />}
      <input ref={filePick} type="file" accept="image/*" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) onPhoto(f, fileKind) }} />
    </div>
  )
}
