// Browser <-> /ws/live client: 16 kHz mic capture, 24 kHz playback, barge-in flush, client-side latency.
import { api } from './api'
export type LiveMsg = Record<string, any> & { type: string }
export type Status = 'idle' | 'connecting' | 'ready' | 'reconnecting' | 'closed' | 'error'

export interface LiveHandlers {
  onMessage: (m: LiveMsg) => void
  onStatus: (s: Status, detail?: string) => void
  onLevel?: (rms: number, speaking: boolean) => void
  /** source 'server': end of turn seen by the server -> first audio; 'client': release / send -> first audio heard */
  onLatency?: (ms: number, source: 'server' | 'client') => void
  onPlaying?: (p: boolean) => void
  /** messages waiting for the socket (sent automatically when it is back) */
  onQueue?: (n: number) => void
}

const PTT_TAIL_MS = 200 // keep sending after release: the last syllable is still in flight from the worklet
const PTT_MIN_MS = 250 // a shorter press is an accidental tap: send nothing

export class LiveClient {
  private ws: WebSocket | null = null
  private cap: AudioContext | null = null
  private play: AudioContext | null = null
  private playNode: AudioWorkletNode | null = null
  private capNode: AudioWorkletNode | null = null
  private stream: MediaStream | null = null
  private closedByUser = false
  private stopped = false
  private sessionId: string | null = null // server ledger session: a reconnect resumes it (drafts survive)
  private retries = 0
  private opts = { site: 'PNQ-B', ptt: false, mic: true, greet: true }
  // client VAD for latency (end of user speech -> first agent audio byte)
  private noiseFloor = 0.01
  captureRate = 0
  private micGain: GainNode | null = null
  private boostTimer: ReturnType<typeof setTimeout> | undefined
  private speechFrames = 0
  private lastVoiceAt = 0
  private userSpoke = false
  private awaitingFirstAudio = false
  private agentPlaying = false
  private lastAudioAt = 0
  private dropOldReply = false // audio of a reply the user just talked over: never play it, never time it
  private dropTimer: ReturnType<typeof setTimeout> | undefined
  private outbox: object[] = [] // taps / photos / text that must not be lost while reconnecting
  muted = false

  private h: LiveHandlers
  constructor(h: LiveHandlers) { this.h = h }

  /**
   * Create and resume both AudioContexts NOW, inside the tap / key handler. iOS Safari (and Chrome's autoplay
   * policy) leave a context created after an `await` suspended: nothing plays and the mic sends silence.
   */
  prime(mic = true) {
    if (!this.play) this.play = new AudioContext({ sampleRate: 24000 })
    this.play.resume().catch(() => {})
    if (mic && !this.cap) {
      try { this.cap = new AudioContext({ sampleRate: 16000 }) } catch { this.cap = new AudioContext() }
      this.cap.resume().catch(() => {})
    }
  }

  async start(opts: Partial<typeof this.opts> = {}) {
    this.opts = { ...this.opts, ...opts }
    this.closedByUser = false
    this.stopped = false
    this.h.onStatus('connecting')
    try {
      this.prime(this.opts.mic)
      await this.play!.audioWorklet.addModule('/worklets/playback.js')
      this.playNode = new AudioWorkletNode(this.play!, 'playback')
      this.playNode.port.onmessage = (e) => {
        if (typeof e.data?.playing === 'boolean') { this.agentPlaying = e.data.playing; this.h.onPlaying?.(e.data.playing) }
      }
      this.playNode.connect(this.play!.destination)
      if (this.opts.mic) await this.startMic()
    } catch (e) {
      await this.stop() // release the mic / contexts we did get, then let the page offer typing instead
      throw e
    }
    await this.keepAwake()
    document.addEventListener('visibilitychange', this.onVisible)
    this.connect()
  }

  private async startMic() {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    })
    // Prefer a 16 kHz context: the browser's own band-limited resampler. Some browsers (Firefox) refuse to connect a
    // mic stream to a context at a different rate; then fall back to the device rate + the worklet's FIR resampler.
    let src: MediaStreamAudioSourceNode
    try {
      if (!this.cap) this.cap = new AudioContext({ sampleRate: 16000 })
      src = this.cap.createMediaStreamSource(this.stream)
    } catch {
      await this.cap?.close().catch(() => {})
      this.cap = new AudioContext()
      src = this.cap.createMediaStreamSource(this.stream)
    }
    this.cap.resume().catch(() => {})
    this.captureRate = this.cap.sampleRate
    this.micGain = this.cap.createGain()
    await this.cap.audioWorklet.addModule('/worklets/capture.js')
    const node = new AudioWorkletNode(this.cap, 'capture')
    node.port.onmessage = (e) => this.onFrame(e.data.pcm as ArrayBuffer, e.data.rms as number)
    src.connect(this.micGain).connect(node)
    // Safari may never call process() on a node that doesn't reach the destination: connect it through silence
    const sink = this.cap.createGain()
    sink.gain.value = 0
    node.connect(sink).connect(this.cap.destination)
    this.capNode = node
  }

  private onFrame(pcm: ArrayBuffer, rms: number) {
    if (!Number.isFinite(rms)) rms = 0 // never let NaN reach the noise floor (it would disable the VAD for good)
    if (!Number.isFinite(this.noiseFloor) || this.noiseFloor <= 0) this.noiseFloor = 0.01
    const thr = Math.max(0.012, this.noiseFloor * 2.8)
    const speaking = rms > thr
    if (!speaking) this.noiseFloor = this.noiseFloor * 0.98 + rms * 0.02
    this.h.onLevel?.(rms, speaking)
    const open = this.ws?.readyState === WebSocket.OPEN
    if (this.opts.ptt) {
      // hold-to-talk: frames go out only while held (plus the release tail); latency is timed from the release
      if (this.muted || !this.pttSending) return
      if (!this.pttStarted) { this.pttBuffer.push(pcm); return } // still under PTT_MIN_MS: maybe an accidental tap
      if (open) this.ws!.send(pcm)
      return
    }
    if (speaking && !this.muted) {
      this.speechFrames++
      this.lastVoiceAt = performance.now()
      if (this.speechFrames >= 3 && !this.agentPlaying) { this.userSpoke = true; this.awaitingFirstAudio = true }
    } else this.speechFrames = 0
    if (open && !this.muted) this.ws!.send(pcm)
  }

  // ---- hold-to-talk
  private pttSending = false // frames flow (held, or in the release tail)
  private pttStarted = false // activity_start was sent (held >= PTT_MIN_MS)
  private pttBuffer: ArrayBuffer[] = []
  private pttDownAt = 0
  private pttStartTimer: ReturnType<typeof setTimeout> | undefined
  private pttEndTimer: ReturnType<typeof setTimeout> | undefined

  pttDown() {
    clearTimeout(this.pttEndTimer)
    if (this.pttSending && this.pttStarted) return // pressed again inside the tail: same turn continues
    this.pttSending = true
    this.pttStarted = false
    this.pttBuffer = []
    this.pttDownAt = performance.now()
    this.bargeIn()
    this.pttStartTimer = setTimeout(() => {
      if (!this.pttSending) return
      this.pttStarted = true
      this.json({ type: 'activity_start' })
      if (this.ws?.readyState === WebSocket.OPEN) for (const b of this.pttBuffer) this.ws.send(b)
      this.pttBuffer = []
    }, PTT_MIN_MS)
  }

  pttUp() {
    if (!this.pttSending) return
    const releasedAt = performance.now()
    if (!this.pttStarted || releasedAt - this.pttDownAt < PTT_MIN_MS) { // a tap, not a turn
      clearTimeout(this.pttStartTimer)
      this.pttSending = false; this.pttBuffer = []
      return
    }
    this.pttEndTimer = setTimeout(() => {
      this.capNode?.port.postMessage({ cmd: 'flush' }) // the partial (< 50 ms) frame still inside the worklet
      setTimeout(() => {
        this.pttSending = false
        this.json({ type: 'activity_end' })
        this.lastVoiceAt = releasedAt; this.userSpoke = true; this.awaitingFirstAudio = true
      }, 40)
    }, PTT_TAIL_MS)
  }

  /** The user starts talking over Munshi: silence it now and drop the rest of that reply when it arrives. */
  private bargeIn() {
    const replying = this.agentPlaying || performance.now() - this.lastAudioAt < 600
    this.flush()
    if (!replying) return
    this.dropOldReply = true
    clearTimeout(this.dropTimer)
    this.dropTimer = setTimeout(() => { this.dropOldReply = false }, 3000) // safety: never mute a new reply for long
  }

  private async connect() {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    let ticket: string
    try {
      // single-use 30 s ticket: the long-lived login token never goes into a URL
      ticket = (await api<{ ticket: string }>('/api/ws-ticket', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ purpose: 'live', resume: this.sessionId ?? undefined }) })).ticket
    } catch {
      this.retry()
      return
    }
    if (this.closedByUser) return
    const q = new URLSearchParams({ site: this.opts.site, ptt: String(this.opts.ptt), greet: String(this.opts.greet), ticket })
    const ws = new WebSocket(`${proto}://${location.host}/ws/live?${q}`)
    ws.binaryType = 'arraybuffer'
    this.ws = ws
    ws.onmessage = (e) => {
      if (e.data instanceof ArrayBuffer) {
        this.lastAudioAt = performance.now()
        if (this.dropOldReply || (this.opts.ptt && this.pttSending)) return // talked over: don't play the old reply
        if (this.awaitingFirstAudio && this.userSpoke) {
          const ms = Math.round(performance.now() - this.lastVoiceAt)
          if (ms > 0 && ms < 15000) {
            this.json({ type: 'turn_metric', latency_ms: ms })
            this.h.onLatency?.(ms, 'client')
          }
          this.awaitingFirstAudio = false; this.userSpoke = false
        }
        this.playNode?.port.postMessage(e.data, [e.data])
        return
      }
      const m = JSON.parse(e.data) as LiveMsg
      if (m.type === 'interrupted') { this.flush(); this.dropOldReply = false; clearTimeout(this.dropTimer) }
      if (m.type === 'turn_complete' && this.dropOldReply) { this.dropOldReply = false; clearTimeout(this.dropTimer) }
      if (m.type === 'latency' && typeof m.latency_ms === 'number') this.h.onLatency?.(m.latency_ms, 'server')
      if (m.type === 'status' && m.state === 'ready') {
        this.retries = 0
        if (typeof m.session_id === 'string') this.sessionId = m.session_id
        this.h.onStatus('ready')
        this.drainOutbox()
      }
      this.h.onMessage(m)
      if (m.type === 'ended') this.stop().then(() => this.h.onStatus('closed', m.code)) // a limit or failure ended it
    }
    ws.onclose = (ev) => {
      if (this.stopped) return
      if (this.closedByUser || ev.code === 4401 || ev.code === 4429) {
        this.stop().then(() => this.h.onStatus('closed', ev.code === 4401 ? 'auth_required' : ev.code === 4429 ? 'limit' : undefined))
        return
      }
      this.retry()
    }
    ws.onerror = () => { if (!this.stopped) this.h.onStatus('error', 'connection error') }
  }

  /** Exponential back-off with jitter: 1, 2, 4, 8, 15, 15 … s (a blip reconnects fast; an outage doesn't hammer). */
  private retry() {
    if (this.closedByUser) return
    this.h.onStatus('reconnecting')
    const base = Math.min(15000, 1000 * 2 ** this.retries)
    this.retries++
    setTimeout(() => !this.closedByUser && this.connect(), base * (0.8 + Math.random() * 0.4))
  }

  /** Confirmation mode: raise mic gain for a few seconds so a short, tired "haan" isn't lost under the noise floor. */
  boostMic(factor = 1.6, ms = 6000) {
    if (!this.micGain || !this.cap) return
    clearTimeout(this.boostTimer)
    this.micGain.gain.setTargetAtTime(factor, this.cap.currentTime, 0.02)
    this.boostTimer = setTimeout(() => this.micGain?.gain.setTargetAtTime(1, this.cap?.currentTime ?? 0, 0.1), ms)
  }

  /** Mark "the user just finished typing" for latency in text mode. */
  markTextTurn() { this.lastVoiceAt = performance.now(); this.userSpoke = true; this.awaitingFirstAudio = true }

  get isOpen() { return this.ws?.readyState === WebSocket.OPEN }
  flush() { this.playNode?.port.postMessage({ cmd: 'flush' }) }
  /** Fire-and-forget control messages (metrics, PTT markers, geo): dropped when the socket is down. */
  json(o: object) { if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(o)) }
  /** User actions (tap, photo, typed text): sent now, or kept and sent as soon as the session is back. */
  send(o: object): 'sent' | 'queued' {
    if (this.ws?.readyState === WebSocket.OPEN && !this.reconnecting) { this.ws.send(JSON.stringify(o)); return 'sent' }
    this.outbox.push(o); this.h.onQueue?.(this.outbox.length)
    return 'queued'
  }
  private get reconnecting() { return this.retries > 0 }
  private drainOutbox() {
    const out = this.outbox; this.outbox = []
    for (const o of out) {
      if ((o as any).type === 'text') this.markTextTurn()
      this.json(o)
    }
    this.h.onQueue?.(0)
  }
  sendText(text: string) {
    if (this.send({ type: 'text', text }) === 'sent') this.markTextTurn()
  }

  // Screen Wake Lock: Android sleeps the screen mid-entry and the mic dies with it.
  private wakeLock: { release(): Promise<void> } | null = null
  private async keepAwake() {
    try { this.wakeLock = await (navigator as any).wakeLock?.request('screen') ?? null } catch { this.wakeLock = null }
  }
  private onVisible = () => {
    if (document.visibilityState !== 'visible' || this.closedByUser) return
    this.keepAwake()
    // a phone call or backgrounding suspends (iOS: "interrupts") both contexts; bring them back
    this.play?.resume().catch(() => {})
    this.cap?.resume().catch(() => {})
  }

  async stop() {
    if (this.stopped) return
    this.stopped = true
    document.removeEventListener('visibilitychange', this.onVisible)
    clearTimeout(this.pttStartTimer); clearTimeout(this.pttEndTimer); clearTimeout(this.boostTimer); clearTimeout(this.dropTimer)
    this.closedByUser = true
    this.outbox = []; this.h.onQueue?.(0)
    this.ws?.close()
    this.stream?.getTracks().forEach((t) => t.stop())
    this.stream = null
    await this.wakeLock?.release().catch(() => {})
    this.wakeLock = null
    await this.cap?.close().catch(() => {})
    await this.play?.close().catch(() => {})
    this.cap = this.play = null
    this.capNode = this.playNode = null
  }
}
