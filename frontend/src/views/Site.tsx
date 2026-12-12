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
import { findCorrections, markCorrections, type Correction } from '../lib/corrections'

type Bubble = { id: number; role: 'user' | 'agent' | 'system'; text: string; live: boolean }
type ToolRow = { id: number; name: string; ms: number; ok: boolean; note?: string }
type Ended = { code: string; message: string }

const LANG_LABEL: Record<string, string> = { hi: 'Hinglish', ta: 'Tanglish', en: 'English' }
const TOOL_LABEL: Record<string, string> = {
  read_challan: 'Read the challan photo', read_truck_plate: 'Read the truck plate', match_delivery: 'Checked against the PO',
  prepare_entry: 'Drafted the entry', commit_entry: 'Saved the entry', mark_attendance: 'Drafted attendance', log_expense: 'Drafted petty cash',
  undo_last: 'Undid the last entry', check_approval: 'Checked the PM decision', explain_policy: 'Looked up the contract', issue_material: 'Drafted material issue',
  cancel_entry: 'Cancelled the draft', today_summary: 'Summarised today', ask_analyst: 'Asked the analyst',
}
const NEXT_LABEL: Record<string, string> = {
  PROCEED: 'all checks passed', CLARIFY: 'needs one more detail', BLOCK: 'blocked', POST_WITH_APPROVAL: 'needs PM approval', ESCALATE: 'sent to PM',
}
const T = {
  hi: { tap: 'Shuru karne ke liye dabaiye', listening: 'Boliye… sun raha hoon', photo: 'Challan photo', type: 'Likhiye…' },
  ta: { tap: 'Thodanga press pannunga', listening: 'Sollunga… kekkaren', photo: 'Challan photo', type: 'Type pannunga…' },
  en: { tap: 'Tap to start', listening: 'Speak… listening', photo: 'Challan photo', type: 'Type…' },
}
// codes that end a session because a daily allowance is used up: Start stays off until the allowance resets
const LIMIT_CODES = new Set(['daily_limit', 'sessions_limit', 'global_limit', 'token_limit'])
const ERR_TEXT: Record<string, string> = {
  live_failed: 'Munshi lost the connection to the voice model. Press Start to try again.',
  photo_denied: 'That photo could not be found. Upload it again.',
  confirm_needs_ids: 'Tap the button on the entry card to confirm.',
}

// Example lines a first-time user (or a judge) can say or tap, per site
const EXAMPLES: Record<string, { text: string; lang: string; gloss: string }[]> = {
  'PNQ-B': [
    { text: 'Ambuja ka truck aaya hai, 400 bag… nahi nahi, 380 bag, challan 4417', lang: 'Hinglish', gloss: 'Ambuja’s truck came: 400 bags… no, 380 bags, challan 4417 (a correction mid-sentence)' },
    { text: 'UltraTech lorry vandhuchu, challan 6620. 205 bag… illa illa, 250 bag', lang: 'Tanglish', gloss: 'UltraTech’s lorry came, challan 6620: 205 bags… no, 250 bags (a correction in Tamil)' },
    { text: 'Tata truck arrived with 3 tons of 12 mm TMT, challan 9032', lang: 'English', gloss: 'A plain English delivery (tons are converted to kg)' },
  ],
  'MAA-C': [
    { text: 'Murugan lorry vandhurukku, 300 cft jalli… illa, 280 cft, challan 7720', lang: 'Tanglish', gloss: 'Murugan’s lorry came: 300 cft aggregate… no, 280 cft, challan 7720 (a correction)' },
    { text: 'Inniki 23 workers vandhaanga, 4 mason, Murugan leave', lang: 'Tanglish', gloss: 'Today 23 workers came, 4 masons, Murugan is on leave' },
    { text: 'UltraTech truck arrived with 240 bags of cement, challan 6650', lang: 'English', gloss: 'A plain English delivery' },
  ],
}

function detectLang(text: string, fallback: string) {
  if (/[஀-௿]/.test(text)) return 'ta'
  if (/[ऀ-ॿ]/.test(text)) return 'hi'
  const l = text.toLowerCase()
  if (/\b(inniki|vandh\w*|seri|sari|podu|illa|venaam|sollunga|enna|aamaa|kambi|jalli|irukku|pannunga)\b/.test(l)) return 'ta'
  // "bag", "challan", "truck", "cement" are site English in every language: they don't make a sentence Hindi
  if (/\b(aaya|aayi|aaye|nahi|nahin|haan|karo|kar|hai|hain|ka|ki|ke|aaj|theek|wala|se|mein|bhi|diya|lekin|sirf|log|ruko|bolo|kitna)\b/.test(l)) return 'hi'
  if (/^[a-z0-9 ,.'?!…-]+$/.test(l) && l.split(/\s+/).length > 2) return 'en'
  return fallback
}

/** User speech with spoken corrections struck through: "~~400~~ 380". */
function Spoken({ text }: { text: string }) {
  return <>{markCorrections(text).map((s, i) => s.kind === 'struck'
    ? <s key={i} className="mx-0.5 text-negative decoration-2" title="Corrected by the speaker">{s.t}</s>
    : s.kind === 'fixed' ? <b key={i} className="font-semibold underline decoration-positive decoration-2 underline-offset-4">{s.t}</b>
      : <span key={i}>{s.t}</span>)}</>
}

/** Reply time, colour-coded as in the spec: < 1 s green, 1–1.5 s amber, > 1.5 s red. */
function LatencyChip({ last, p50, n, how }: { last: number | null; p50: number | null; n: number; how: string }) {
  const tone = last == null ? 'bg-raised text-muted' : last < 1000 ? 'bg-positive text-white' : last <= 1500 ? 'bg-amber text-ink' : 'bg-negative text-white'
  return (
    <span className={`tabular inline-flex h-8 items-center gap-1.5 rounded-[3px] px-2.5 text-[13px] font-semibold ${tone}`} title={`Measured: ${how}`}>
      <Icon name="clock" size={15} />Reply {fmtMs(last)}
      {p50 != null && n > 1 && <span className="font-normal opacity-85">· median {fmtMs(p50)} · n={n}</span>}
    </span>
  )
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
  const [corrections, setCorrections] = useState<Correction[]>([])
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
  const [latHow, setLatHow] = useState('end of your speech → first word of the reply')
  const [level, setLevel] = useState(0)
  const [speaking, setSpeaking] = useState(false)
  const levelAt = useRef(0)
  const speakingRef = useRef(false)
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
  const [outbox, setOutbox] = useState(0) // taps / photos / text waiting for the session to reconnect
  const [forceOffline, setForceOffline] = useState(false)
  const [micOn, setMicOn] = useState(true) // false: a text-only session (no mic, or the user chose typing)
  const [micBlocked, setMicBlocked] = useState<null | { denied: boolean; detail: string }>(null)
  const [ended, setEnded] = useState<Ended | null>(null)
  const [photoBusy, setPhotoBusy] = useState<string | null>(null)
  const photoTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const [showExamples, setShowExamples] = useState(() => localStorage.getItem('munshi.examples') !== '0')
  const countQueue = useCallback(async () => { try { setQueued((await listEntries()).filter((e) => ['queued', 'uploading', 'failed'].includes(e.status)).length) } catch { /* no IndexedDB */ } }, [])
  const client = useRef<LiveClient | null>(null)
  const starting = useRef(false)
  const ids = useRef(1)
  const scroller = useRef<HTMLDivElement>(null)
  const prevDraft = useRef<Card | null>(null)

  const sys = useCallback((t: string) => setBubbles((bs) => [...bs, { id: ids.current++, role: 'system', text: t, live: false }]), [])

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
  const photoDone = useCallback(() => { clearTimeout(photoTimer.current); setPhotoBusy(null) }, [])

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
          if (!m.partial) {
            const cs = findCorrections(m.text)
            if (cs.length) setCorrections(cs)
            if (/\bphoto\s*(le\s*lo|lo|lijiye|edu|edunga|take)\b|फोटो/i.test(m.text)) setCamera('challan') // F7
          }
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
        if (m.name === 'read_challan' || m.name === 'read_truck_plate') photoDone()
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
        setCard(null); prevDraft.current = null; setBasket([]); setCorrections([])
        break
      case 'approval':
        setCard((c) => (c && c.posted?.delivery_id === m.delivery_id ? { ...c, approval: m } : c))
        feedback(m.decision === 'approved' ? 'posted' : 'blocked')
        break
      case 'error':
        if (String(m.code ?? '').startsWith('photo')) photoDone()
        sys(`Problem: ${ERR_TEXT[m.code] ?? m.message ?? m.code}`)
        break
      case 'notice':
        setNotice(m.message)
        break
      case 'confirm_tap_required': // too noisy to hear "haan" twice: only the button can save this entry now
        setAwaitIds(m.draft_ids ?? [])
        setNotice(m.message ?? 'Too noisy to hear you. Tap the button on the card to save.')
        feedback('your_turn')
        break
      case 'ended':
        setAwaitIds([])
        setEnded({ code: String(m.code ?? 'ended'), message: String(m.message ?? 'The session ended.') })
        sys(`Session ended: ${m.message ?? m.code}`)
        setTimeout(refreshUsage, 1500)
        break
    }
  }, [push, closeBubbles, photoDone, sys, refreshUsage])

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
      const url = URL.createObjectURL(blob)
      const audio = new Audio(url)
      const free = () => URL.revokeObjectURL(url)
      audio.onended = free; audio.onerror = free
      audio.onplaying = () => { firstAudioMs.current = Math.round(performance.now() - t0) }
      try { await audio.play() } catch (e) { free(); throw e }
      if (text) setBubbles((bs) => [...bs, { id: ids.current++, role: 'agent', text, live: false }])
      return true
    } catch { return false } finally { clearTimeout(timer) }
  }

  const pendingPhoto = useRef<{ pid: string; kind: 'challan' | 'truck' } | null>(null)
  const limitReached = (ended != null && LIMIT_CODES.has(ended.code)) || (usage?.enabled === true && usage.minutes_left <= 0.25)

  /**
   * Start a session. Synchronous up to c.prime(): it must run inside the tap / key event, or iOS keeps audio suspended.
   * mic=false starts a text-only session (mic blocked, or the user tapped an example / pressed Send).
   */
  function start(mic = true, firstText?: string) {
    if (starting.current || client.current || limitReached) return
    starting.current = true
    const t0 = performance.now()
    const usePtt = mic && ptt
    const how = !mic ? 'your message sent → first word of the reply' : usePtt ? 'you release Space / the mic → first word of the reply' : 'end of your speech (server) → first word of the reply'
    const c = new LiveClient({
      onMessage,
      onStatus: (s, detail) => {
        if (s === 'closed') {
          if (client.current === c) client.current = null
          setStatus('idle'); setHeld(false); setAgentPlaying(false); setPaused(null)
          if (detail === 'auth_required') setEnded({ code: 'auth_required', message: 'Your login has expired. Log out and log in again.' })
          setTimeout(refreshUsage, 1500)
          return
        }
        setStatus(s)
      },
      onLevel: (rms, sp) => {
        if (!sp) { quiet.current = quiet.current * 0.97 + rms * 0.03; if (quiet.current > 0.045 && !headset.current) setLoud(true) }
        const now = performance.now() // ~10 updates a second is enough for the meter; 20 renders/s is heavy on cheap phones
        if (now - levelAt.current > 100 || sp !== speakingRef.current) { levelAt.current = now; speakingRef.current = sp; setLevel(rms); setSpeaking(sp) }
      },
      onLatency: (ms, source) => {
        // hold-to-talk and typing: timed on this device from the release / send; auto-listen: the server's end-of-turn timing
        if ((source === 'client') !== (usePtt || !mic)) return
        setLatency(ms); setLats((l) => [...l, ms].slice(-50))
      },
      onPlaying: setAgentPlaying,
      onQueue: setOutbox,
    })
    client.current = c
    c.prime(mic)
    setLatHow(how)
    setEnded(null); setMicBlocked(null); setNotice(null); setMicOn(mic)
    if (pendingPhoto.current) { c.send({ type: 'photo', photo_id: pendingPhoto.current.pid, kind: pendingPhoto.current.kind }); pendingPhoto.current = null }
    if (firstText) c.sendText(firstText)
    void (async () => {
      try {
        const greeted = mic && !firstText && navigator.onLine ? await playGreeting(t0) : false
        await c.start({ site, ptt: usePtt, mic, greet: !greeted && !firstText })
        navigator.geolocation?.getCurrentPosition((p) => c.json({ type: 'geo', lat: p.coords.latitude, lng: p.coords.longitude, acc: p.coords.accuracy }), () => {}, { timeout: 8000 })
      } catch (e) {
        if (client.current === c) client.current = null
        setStatus('idle')
        const err = e as DOMException
        setMicBlocked({ denied: err?.name === 'NotAllowedError' || err?.name === 'SecurityError', detail: err?.message || String(e) })
      } finally { starting.current = false }
    })()
  }

  async function stop() {
    const c = client.current
    client.current = null
    setStatus('idle'); setHeld(false); setPaused(null)
    await c?.stop()
    setTimeout(refreshUsage, 1500)
  }

  /** From a text-only session to voice: end it, then start with the mic (the server allows one session per user). */
  async function switchToMic() { await stop(); setTimeout(() => start(true), 500) }

  function say(t: string) { // typed text or a tapped example
    push('user', t, false)
    setShowExamples(false)
    if (client.current) client.current.sendText(t)
    else start(false, t)
  }

  async function onPhoto(blob: Blob, kind: 'challan' | 'truck') {
    setCamera(null)
    const label = kind === 'truck' ? 'Truck plate' : 'Challan'
    clearTimeout(photoTimer.current)
    setPhotoBusy(`Uploading ${label.toLowerCase()} photo…`)
    let pid: string
    try { pid = await uploadPhoto(blob, kind) } catch (e) {
      setPhotoBusy(null)
      sys(`${label} photo did not upload (${(e as Error).message}). Check the network and try again.`)
      return
    }
    if (client.current) {
      const how = client.current.send({ type: 'photo', photo_id: pid, kind })
      sys(how === 'sent' ? `${label} photo sent` : `${label} photo saved. It goes to Munshi as soon as the connection is up.`)
      setPhotoBusy(`Reading the ${label.toLowerCase()}…`)
      photoTimer.current = setTimeout(() => setPhotoBusy(null), 25000)
    } else {
      setPhotoBusy(null)
      pendingPhoto.current = { pid, kind }
      sys(`${label} photo ready. Munshi will read it when you start.`)
    }
  }

  const live = status === 'ready' || status === 'reconnecting'
  const t = T[(lang as keyof typeof T)] ?? T.hi
  const sorted = [...lats].sort((a, b) => a - b)
  const p50 = sorted.length ? sorted[Math.floor((sorted.length - 1) / 2)] : null
  const usingPtt = ptt && micOn

  const listening = live && micOn && !paused && (!ptt || held)
  const statusWord = paused && live ? 'Paused' : live && !micOn ? 'Text chat' : live && ptt && !held ? 'Ready' : status === 'ready' ? 'Live' : status === 'connecting' ? 'Connecting' : status === 'reconnecting' ? 'Reconnecting' : status === 'error' ? 'Problem' : 'Not started'
  const statusDot = paused && live ? 'bg-steel' : live && (!micOn || (ptt && !held)) ? 'bg-positive' : status === 'ready' ? 'bg-signal blink' : status === 'connecting' || status === 'reconnecting' ? 'bg-amber blink' : status === 'error' ? 'bg-negative' : 'bg-steel'
  const micLabel = status === 'connecting' ? 'Connecting…' : limitReached && !live ? 'Daily limit reached'
    : live ? (!micOn ? 'Tap to use the mic' : paused ? 'Paused · tap to resume' : ptt ? (held ? 'Listening… release to send' : 'Hold to talk') : 'Listening · tap to pause') : 'Start'
  const siteName = siteInfo?.name ?? (site === 'MAA-C' ? 'Tower C · Chennai' : 'Tower B · Pune')
  const hasUserTurn = bubbles.some((b) => b.role === 'user')
  const examples = EXAMPLES[site] ?? EXAMPLES['PNQ-B']
  const chip = <LatencyChip last={latency} p50={p50} n={lats.length} how={latHow} />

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
    if (!live) return
    const away = () => { if (paused !== 'manual') setMute('away') }
    const back = () => { if (document.visibilityState === 'visible' && document.hasFocus() && paused === 'away') setMute(null) }
    const vis = () => (document.visibilityState === 'hidden' ? away() : back())
    window.addEventListener('blur', away); window.addEventListener('focus', back); document.addEventListener('visibilitychange', vis)
    return () => { window.removeEventListener('blur', away); window.removeEventListener('focus', back); document.removeEventListener('visibilitychange', vis) }
  }, [live, paused, ptt])

  const pttPress = () => { if (live && usingPtt && !paused && !held) { client.current?.pttDown(); setHeld(true) } }
  const pttRelease = () => { if (held) { client.current?.pttUp(); setHeld(false) } }

  // desktop: Space starts, ends, or (hold-to-talk) holds the mic
  useEffect(() => {
    const typingIn = (e: KeyboardEvent) => e.target instanceof HTMLElement && (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable)
    const down = (e: KeyboardEvent) => {
      if (typingIn(e)) return
      if (e.code === 'Escape' && live) { e.preventDefault(); stop(); return }
      if (e.code === 'KeyM' && live && !ptt) { e.preventDefault(); setMute(paused ? null : 'manual'); return }
      if (e.code !== 'Space') return
      // Space is ours: never let it also "click" the button that has focus (Upload challan, Type, …)
      e.preventDefault()
      if (document.activeElement instanceof HTMLElement && document.activeElement !== document.body) document.activeElement.blur()
      if (e.repeat || paused) return
      if (!live) { if (status !== 'connecting') start(true) }
      else if (!micOn) return
      else if (ptt) pttPress()
      else stop()
    }
    const up = (e: KeyboardEvent) => {
      if (e.code !== 'Space' || typingIn(e)) return
      e.preventDefault() // a button activates on keyup: stop that too
      pttRelease()
    }
    window.addEventListener('keydown', down); window.addEventListener('keyup', up)
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up) }
  })

  // laptops: pick the challan from a file instead of a webcam auto-snap
  const touch = typeof matchMedia !== 'undefined' && matchMedia('(pointer: coarse)').matches
  const filePick = useRef<HTMLInputElement>(null)
  const [fileKind, setFileKind] = useState<'challan' | 'truck'>('challan')
  const pickPhoto = (kind: 'challan' | 'truck') => { if (touch) { setCamera(kind); return } setFileKind(kind); filePick.current?.click() }

  const linkBtn = 'min-h-11 shrink-0 px-2 text-[14px] font-semibold underline'
  const notices = ((paused && live) || status === 'reconnecting' || !online || queued > 0 || outbox > 0 || notice || micBlocked || ended || photoBusy || limitReached || (loud && status === 'ready')) && (
    <div className="space-y-2">
      {micBlocked && (
        <Notice tone="negative" icon="mic" action={<Button size="md" variant="primary" icon="keyboard" onClick={() => { setTyping(true); start(false) }}>Continue by typing</Button>}>
          {micBlocked.denied
            ? <><b className="font-semibold">Microphone is blocked.</b> Click the lock icon in the address bar → Microphone → Allow, then press Start. Or type instead.</>
            : <><b className="font-semibold">No microphone found.</b> Plug one in or use a phone, or type instead. <span className="opacity-75">({micBlocked.detail})</span></>}
        </Notice>
      )}
      {ended && LIMIT_CODES.has(ended.code) && <Notice tone="negative" icon="clock">
        <b className="font-semibold">Today’s AI voice minutes are used up.</b> They reset at midnight (site time). Entries already saved are safe.</Notice>}
      {!ended && limitReached && !live && <Notice tone="negative" icon="clock"><b className="font-semibold">Today’s AI voice minutes are used up.</b> They reset at midnight (site time).</Notice>}
      {ended && ended.code === 'model_unavailable' && <Notice tone="warning" icon="refresh"
        action={<Button size="md" variant="primary" icon="refresh" onClick={() => start(true)}>Restart</Button>}>{ended.message}</Notice>}
      {ended && ended.code === 'auth_required' && <Notice tone="negative" icon="lock" action={<Button size="md" onClick={logout}>Log in again</Button>}>{ended.message}</Notice>}
      {ended && ended.code === 'already_live' && <Notice tone="warning" icon="info">{ended.message}</Notice>}
      {ended && !LIMIT_CODES.has(ended.code) && !['model_unavailable', 'auth_required', 'already_live'].includes(ended.code) && (
        <Notice icon="info" action={<button className={linkBtn} onClick={() => setEnded(null)}>OK</button>}>{ended.message}</Notice>)}
      {paused && live && <Notice tone="neutral" icon="mic" action={<button className={linkBtn} onClick={() => setMute(null)}>Resume</button>}>
        {paused === 'away' ? 'Paused while you were away. Munshi is not listening.' : 'Paused. Munshi is not listening.'}</Notice>}
      {status === 'reconnecting' && <Notice tone="warning" icon="refresh"
        action={online && !forceOffline ? <button onClick={() => setForceOffline(true)} className={linkBtn}>Record offline</button> : undefined}>
        Reconnecting… Your entry is kept.</Notice>}
      {outbox > 0 && status === 'reconnecting' && <Notice tone="warning" icon="inbox">{outbox} action{outbox > 1 ? 's' : ''} waiting · sent when Munshi reconnects</Notice>}
      {photoBusy && <Notice icon="photo"><span className="blink">{photoBusy}</span></Notice>}
      {!online && <Notice tone="negative" icon="wifiOff">Offline. Entries are kept on this device.</Notice>}
      {queued > 0 && <Notice tone="warning" icon="inbox">{queued} waiting to upload</Notice>}
      {notice && <Notice icon="info" action={<button className="grid h-11 w-11 shrink-0 place-items-center" onClick={() => setNotice(null)} aria-label="Dismiss"><Icon name="x" size={18} /></button>}>{notice}</Notice>}
      {loud && status === 'ready' && <Notice icon="volume" action={<button className={linkBtn} onClick={() => setLoud(false)}>OK</button>}>Very loud. Try earphones or hold-to-talk.</Notice>}
    </div>
  )

  const awaitingTap = !!card?.draft_id && !card?.posted && awaitIds.length > 0
  const entry = (
    <>
      {basket.length > 1 && (
        <div className="slide-in cut-br overflow-hidden bg-surface">
          <div className="p-4">
            <div className="mb-2 flex items-center justify-between gap-3">
              <span className="text-[15px] font-semibold">{basket.length} entries to confirm</span>
              <Button variant="primary" size="lg" icon="check" onClick={() => client.current?.send({ type: 'confirm_tap', draft_ids: basket.map((b) => b.draft_id) })}>Confirm all</Button>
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
      {card && <ReadbackCard card={card} lang={lang} corrections={corrections}
        awaiting={live && awaitingTap} queued={status === 'reconnecting' && awaitingTap}
        onConfirm={(id) => { client.current?.send({ type: 'confirm_tap', draft_ids: awaitIds.length ? awaitIds : [id] }); setAwaitIds([]) }}
        onReject={() => { client.current?.send({ type: 'reject_tap', draft_ids: awaitIds.length ? awaitIds : card.draft_id ? [card.draft_id] : [] }); setAwaitIds([]) }}
        onUndo={() => client.current?.sendText('Last entry undo karo')} onClose={() => { setCard(null); setCorrections([]) }} />}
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
      disabled={!live && (limitReached || status === 'connecting')}
      className={`grid touch-none select-none place-items-center rounded-full text-white transition disabled:opacity-40 ${big ? 'h-[104px] w-[104px]' : 'h-[84px] w-[84px]'} ${listening ? 'bg-signal mic-live' : live ? (paused ? 'bg-steel' : 'bg-ink hover:bg-ink-2') : 'bg-ink hover:bg-ink-2'} ${agentPlaying ? 'ring-4 ring-steel/40' : ''}`}
      onClick={() => {
        if (!live) { if (status !== 'connecting') start(true); return }
        if (!micOn) { switchToMic(); return }
        if (!ptt) setMute(paused ? null : 'manual') // a tap on the live mic pauses; ending is its own button
      }}
      onPointerDown={(e) => { if (live && usingPtt && !paused) { e.currentTarget.setPointerCapture(e.pointerId); pttPress() } }}
      onPointerUp={pttRelease}
      onPointerCancel={pttRelease}
      onLostPointerCapture={pttRelease}
      onContextMenu={(e) => e.preventDefault()}
      style={listening && speaking ? { transform: `scale(${1 + Math.min(level * 4, 0.12)})` } : undefined}
    >
      <Icon name={live && micOn && !ptt ? (paused ? 'mic' : 'pause') : 'mic'} size={big ? 40 : 34} stroke={2} />
    </button>
  )
  const pttSwitch = (
    <button role="switch" aria-checked={ptt} disabled={live} onClick={() => setPtt((v) => !v)} title={live ? 'Change before starting' : 'For very loud sites'}
      className={`press -mx-2 flex min-h-11 items-center gap-2 rounded-[3px] px-2 text-[14px] ${live ? 'text-steel' : 'text-ink-2 hover:bg-raised'}`}>
      <span className={`relative h-6 w-11 shrink-0 rounded-full transition-colors ${ptt ? 'bg-ink' : 'bg-control'} ${live ? 'opacity-50' : ''}`}>
        <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white transition-[left] ${ptt ? 'left-[22px]' : 'left-0.5'}`} />
      </span>
      Hold-to-talk
    </button>
  )
  const typeForm = typing && (
    <form className="flex gap-2 border-t border-border bg-surface px-3 py-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) { say(text.trim()); setText('') } }}>
      <input autoFocus className="h-11 flex-1 rounded-[3px] border border-control bg-surface px-3 text-base outline-none focus:border-ink" value={text} onChange={(e) => setText(e.target.value)} placeholder={t.type} aria-label="Type a message" />
      <Button variant="primary" size="lg" icon="send" aria-label="Send" disabled={!text.trim() || limitReached}>Send</Button>
    </form>
  )

  const whatToSay = !hasUserTurn && (online && !forceOffline) && (
    showExamples ? (
      <div className="slide-in cut-br mx-auto w-full max-w-xl bg-surface p-4 text-left">
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="spec">What to say</div>
            <p className="mt-0.5 text-[15px] text-ink-2">Speak the way you talk on site. Hindi, Tamil and English all work, mixed too.</p>
          </div>
          <button className="press -mr-2 -mt-2 grid h-11 w-11 shrink-0 place-items-center rounded-[3px] text-muted hover:bg-raised" aria-label="Hide examples"
            onClick={() => { setShowExamples(false); localStorage.setItem('munshi.examples', '0') }}><Icon name="x" size={18} /></button>
        </div>
        <ol className="mt-3 space-y-2 text-[14px]">
          <li className="flex items-center gap-2"><span className="tabular grid h-6 w-6 shrink-0 place-items-center rounded-full bg-ink text-[12px] font-bold text-white">1</span>
            <span className="flex-1">Upload the challan photo <span className="text-muted">(optional: Munshi checks it against what you say)</span></span>
            <Button size="md" icon={touch ? 'camera' : 'file'} onClick={() => pickPhoto('challan')}>Challan</Button></li>
          <li className="flex items-center gap-2"><span className="tabular grid h-6 w-6 shrink-0 place-items-center rounded-full bg-ink text-[12px] font-bold text-white">2</span>
            <span>{usingPtt && !touch ? <>Hold <kbd className="rounded-[3px] border border-control px-1.5 text-[12px] font-semibold">Space</kbd> and say one of these, or tap it to send as text:</> : 'Say one of these, or tap it to send as text:'}</span></li>
        </ol>
        <div className="mt-2 space-y-2">
          {examples.map((x) => (
            <button key={x.text} disabled={limitReached} onClick={() => say(x.text)}
              className="press block w-full rounded-[3px] border border-control bg-ground px-3 py-2.5 text-left hover:border-ink disabled:opacity-50">
              <span className="flex items-baseline gap-2"><Pill>{x.lang}</Pill><span className="text-[16px] font-semibold leading-snug"><Spoken text={x.text} /></span></span>
              <span className="mt-1 block text-[13px] text-muted">{x.gloss}</span>
            </button>
          ))}
        </div>
        <p className="mt-3 flex items-center gap-1.5 text-[14px] text-ink-2"><span className="tabular grid h-6 w-6 shrink-0 place-items-center rounded-full bg-ink text-[12px] font-bold text-white">3</span>
          Munshi reads it back. Say “haan” / “yes”, or tap the green button. Nothing is saved before that.</p>
      </div>
    ) : (
      <div className="text-center"><button className="min-h-11 px-3 text-[14px] font-semibold text-ink-2 underline" onClick={() => { setShowExamples(true); localStorage.setItem('munshi.examples', '1') }}>What can I say?</button></div>
    )
  )

  const conversation = (
    <div ref={scroller} className="min-h-0 flex-1 space-y-2.5 overflow-y-auto px-3 py-3 lg:px-6 lg:py-5">
      {(!online || forceOffline) && <OfflinePanel site={site} userId={me.id} onChange={countQueue} />}
      {bubbles.length === 0 && (online && !forceOffline) && (
        <div className="flex flex-col items-center justify-center py-4 text-center">
          <p className="text-[24px] font-semibold tracking-[-0.01em] lg:text-[30px]">{live ? t.listening : 'Say the delivery in one go'}</p>
          <div className="mt-4 flex items-center gap-2 text-[13px] text-ink-2">
            {([['mic', 'Speak'], ['camera', 'Snap challan'], ['check', 'Say “haan”']] as [IconName, string][]).map(([ic, l], i) => (
              <span key={l} className="flex items-center gap-2">{i > 0 && <Icon name="chevron" size={14} className="text-steel" />}<span className="flex items-center gap-1.5 bg-surface px-3 py-1.5"><Icon name={ic} size={15} />{l}</span></span>
            ))}
          </div>
          {!live && <p className="mt-4 hidden text-[13px] text-muted lg:block">Press <kbd className="rounded-[3px] border border-control bg-surface px-1.5 py-0.5 font-sans text-[12px] font-semibold">Space</kbd> or click Start</p>}
        </div>
      )}
      {whatToSay}
      {bubbles.map((b) => b.role === 'system' ? (
        <div key={b.id} className="slide-in py-0.5 text-center text-[13px] text-muted">{b.text}</div>
      ) : (
        <div key={b.id} className={`slide-in flex ${b.role === 'user' ? 'justify-end' : 'justify-start'}`}>
          <div className={`max-w-[86%] px-4 py-2.5 text-[17px] leading-snug lg:max-w-[70%] ${b.role === 'user' ? 'rounded-[14px] rounded-br-[3px] bg-surface text-ink' : 'rounded-[14px] rounded-bl-[3px] bg-ink text-white'} ${b.live ? 'opacity-60' : ''}`}>
            {b.role === 'user' && !b.live ? <Spoken text={b.text} /> : b.text}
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
              {usage?.enabled && <span className={`tabular ${usage.minutes_left < 3 ? 'font-semibold text-negative' : ''}`}>{usage.minutes_left}/{usage.limits.minutes_per_day} AI min left</span>}
            </span>
            <span className="flex items-center gap-1.5 font-semibold"><span className={`h-2 w-2 rounded-full ${statusDot}`} />{statusWord}</span>
            <button disabled={live} onClick={logout} className="press grid h-11 w-11 place-items-center rounded-[3px] text-muted hover:bg-raised disabled:opacity-30" aria-label="Log out" title={live ? 'End the session to log out' : 'Log out'}>
              <Icon name="logout" size={18} />
            </button>
          </div>
        </div>
        <div className="mx-auto max-w-md px-4 pb-3 lg:hidden">
          <h1 className="truncate text-[19px] font-semibold leading-tight">{siteName}</h1>
          <div className="mt-0.5 flex gap-3 text-[13px] text-muted"><span>{LANG_LABEL[lang] ?? lang}</span>{usage?.enabled && <span className="tabular">{usage.minutes_left}/{usage.limits.minutes_per_day} AI min left</span>}</div>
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
                <div className="text-[13px] text-muted">{live ? (!micOn ? 'Typing only · the mic is off' : ptt ? 'Only hears you while Space is held · Esc ends' : 'M pauses · Esc ends') : 'or press Space'}</div>
                <div className="mt-2">{chip}</div>
                <div className="mt-3 flex flex-wrap gap-2">
                  <Button size="md" icon="keyboard" onClick={() => setTyping((v) => !v)} className={typing ? 'border-ink' : ''}>Type</Button>
                  <Button size="md" icon="file" onClick={() => pickPhoto('challan')}>Upload challan</Button>
                  <Button size="md" icon="truck" onClick={() => pickPhoto('truck')}>Truck photo</Button>
                  {live && micOn && !ptt && <Button size="md" icon={paused ? 'mic' : 'pause'} onClick={() => setMute(paused ? null : 'manual')}>{paused ? 'Resume' : 'Pause'}</Button>}
                  {live && <Button size="md" variant="danger" icon="stop" onClick={() => stop()}>End</Button>}
                </div>
              </div>
            </div>
            <div className="border-t border-rule px-5 py-1.5">{pttSwitch}</div>
          </div>
        </aside>
      </div>

      {/* phone controls */}
      <footer className="mx-auto w-full max-w-md border-t border-border bg-surface px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2 lg:hidden">
        <div className="mb-2 flex justify-center">{chip}</div>
        <div className="grid grid-cols-[1fr_auto_1fr] items-start gap-2">
          <button className={`press flex min-h-14 flex-col items-center justify-center gap-1 rounded-[3px] py-2 text-[13px] font-medium ${typing ? 'bg-raised text-ink' : 'text-ink-2 hover:bg-raised'}`} onClick={() => setTyping((v) => !v)} aria-pressed={typing}>
            <Icon name="keyboard" size={24} />Type
          </button>
          <div className="flex flex-col items-center">
            {micButton(false)}
            <span className="mt-1.5 text-center text-[13px] font-semibold">{micLabel}</span>
          </div>
          <button className="press flex min-h-14 flex-col items-center justify-center gap-1 rounded-[3px] py-2 text-[13px] font-medium text-ink-2 hover:bg-raised" onClick={() => pickPhoto('challan')}>
            <Icon name="camera" size={24} />Challan
          </button>
        </div>
        <div className="mt-2 flex items-center justify-between border-t border-rule pt-1 text-[14px]">
          {live ? <button className="press -mx-2 flex min-h-11 items-center gap-1.5 rounded-[3px] px-2 font-semibold text-negative hover:bg-raised" onClick={() => stop()}><Icon name="stop" size={16} />End session</button> : pttSwitch}
          <button className="press -mx-2 flex min-h-11 items-center gap-1.5 rounded-[3px] px-2 font-medium text-ink-2 hover:bg-raised" onClick={() => pickPhoto('truck')}>
            <Icon name="truck" size={16} />Truck plate
          </button>
        </div>
      </footer>
      {camera && <CameraOverlay kind={camera} auto={touch} onCapture={onPhoto} onClose={() => setCamera(null)} />}
      <input ref={filePick} type="file" accept="image/*" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) onPhoto(f, fileKind) }} />
    </div>
  )
}
