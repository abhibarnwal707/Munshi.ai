// Browser <-> /ws/live client: 16 kHz mic capture, 24 kHz playback, barge-in flush, client-side latency.
import { api } from './api'
export type LiveMsg = Record<string, any> & { type: string }
export type Status = 'idle' | 'connecting' | 'ready' | 'reconnecting' | 'closed' | 'error'

export interface LiveHandlers {
  onMessage: (m: LiveMsg) => void
  onStatus: (s: Status, detail?: string) => void
  onLevel?: (rms: number, speaking: boolean) => void
  onLatency?: (ms: number) => void
  onPlaying?: (p: boolean) => void
}

export class LiveClient {
  private ws: WebSocket | null = null
  private cap: AudioContext | null = null
  private play: AudioContext | null = null
  private playNode: AudioWorkletNode | null = null
  private stream: MediaStream | null = null
  private closedByUser = false
  private opts = { site: 'PNQ-B', ptt: false, mic: true }
  // client VAD for latency (end of user speech -> first agent audio byte)
  private noiseFloor = 0.01
  captureRate = 0
  private speechFrames = 0
  private lastVoiceAt = 0
  private userSpoke = false
  private awaitingFirstAudio = false
  private agentPlaying = false
  muted = false

  private h: LiveHandlers
  constructor(h: LiveHandlers) { this.h = h }

  async start(opts: Partial<typeof this.opts> = {}) {
    this.opts = { ...this.opts, ...opts }
    this.closedByUser = false
    this.h.onStatus('connecting')
    this.play = new AudioContext({ sampleRate: 24000 })
    await this.play.audioWorklet.addModule('/worklets/playback.js')
    this.playNode = new AudioWorkletNode(this.play, 'playback')
    this.playNode.port.onmessage = (e) => {
      if (typeof e.data?.playing === 'boolean') { this.agentPlaying = e.data.playing; this.h.onPlaying?.(e.data.playing) }
    }
    this.playNode.connect(this.play.destination)
    if (this.opts.mic) await this.startMic()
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
      this.cap = new AudioContext({ sampleRate: 16000 })
      src = this.cap.createMediaStreamSource(this.stream)
    } catch {
      await this.cap?.close().catch(() => {})
      this.cap = new AudioContext()
      src = this.cap.createMediaStreamSource(this.stream)
    }
    this.captureRate = this.cap.sampleRate
    await this.cap.audioWorklet.addModule('/worklets/capture.js')
    const node = new AudioWorkletNode(this.cap, 'capture')
    node.port.onmessage = (e) => this.onFrame(e.data.pcm as ArrayBuffer, e.data.rms as number)
    src.connect(node)
  }

  private onFrame(pcm: ArrayBuffer, rms: number) {
    if (!Number.isFinite(rms)) rms = 0 // never let NaN reach the noise floor (it would disable the VAD for good)
    if (!Number.isFinite(this.noiseFloor) || this.noiseFloor <= 0) this.noiseFloor = 0.01
    const thr = Math.max(0.012, this.noiseFloor * 2.8)
    const speaking = rms > thr
    if (!speaking) this.noiseFloor = this.noiseFloor * 0.98 + rms * 0.02
    const now = performance.now()
    if (speaking) {
      this.speechFrames++
      this.lastVoiceAt = now
      if (this.speechFrames >= 3 && !this.agentPlaying) { this.userSpoke = true; this.awaitingFirstAudio = true }
    } else this.speechFrames = 0
    this.h.onLevel?.(rms, speaking)
    if (this.ws?.readyState === WebSocket.OPEN && !this.muted && !this.opts.ptt) this.ws.send(pcm)
    if (this.opts.ptt && this.pttHeld && this.ws?.readyState === WebSocket.OPEN) this.ws.send(pcm)
  }

  private pttHeld = false
  pttDown() { this.pttHeld = true; this.flush(); this.json({ type: 'activity_start' }) }
  pttUp() { this.pttHeld = false; this.lastVoiceAt = performance.now(); this.userSpoke = true; this.awaitingFirstAudio = true; this.json({ type: 'activity_end' }) }

  private async connect() {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    let ticket: string
    try {
      // single-use 30 s ticket: the long-lived login token never goes into a URL
      ticket = (await api<{ ticket: string }>('/api/ws-ticket', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ purpose: 'live' }) })).ticket
    } catch {
      this.h.onStatus('reconnecting')
      setTimeout(() => !this.closedByUser && this.connect(), 2000)
      return
    }
    if (this.closedByUser) return
    const q = new URLSearchParams({ site: this.opts.site, ptt: String(this.opts.ptt), ticket })
    const ws = new WebSocket(`${proto}://${location.host}/ws/live?${q}`)
    ws.binaryType = 'arraybuffer'
    this.ws = ws
    ws.onmessage = (e) => {
      if (e.data instanceof ArrayBuffer) {
        if (this.awaitingFirstAudio && this.userSpoke) {
          const ms = Math.round(performance.now() - this.lastVoiceAt)
          if (ms > 0 && ms < 15000) this.json({ type: 'turn_metric', latency_ms: ms })
          this.awaitingFirstAudio = false; this.userSpoke = false
        }
        this.playNode?.port.postMessage(e.data, [e.data])
        return
      }
      const m = JSON.parse(e.data) as LiveMsg
      if (m.type === 'interrupted') this.flush()
      if (m.type === 'latency' && typeof m.latency_ms === 'number') this.h.onLatency?.(m.latency_ms) // server-measured
      if (m.type === 'status' && m.state === 'ready') this.h.onStatus('ready')
      if (m.type === 'ended') { this.closedByUser = true; this.ws?.close(); this.flush() } // a limit ended the session
      this.h.onMessage(m)
    }
    ws.onclose = (ev) => {
      if (this.closedByUser || ev.code === 4401 || ev.code === 4429) { this.closedByUser = true; this.h.onStatus('closed'); return }
      this.h.onStatus('reconnecting')
      setTimeout(() => !this.closedByUser && this.connect(), 1200)
    }
    ws.onerror = () => this.h.onStatus('error', 'connection error')
  }

  /** Mark "the user just finished typing" for latency in text mode. */
  markTextTurn() { this.lastVoiceAt = performance.now(); this.userSpoke = true; this.awaitingFirstAudio = true }

  flush() { this.playNode?.port.postMessage({ cmd: 'flush' }) }
  json(o: object) { if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(o)) }
  sendText(text: string) { this.markTextTurn(); this.json({ type: 'text', text }) }

  async stop() {
    this.closedByUser = true
    this.ws?.close()
    this.stream?.getTracks().forEach((t) => t.stop())
    await this.cap?.close().catch(() => {})
    await this.play?.close().catch(() => {})
    this.cap = this.play = null
  }
}
