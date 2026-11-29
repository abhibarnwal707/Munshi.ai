// Demo mode (improvement F): a site-noise generator played through the speakers so the noise is physically present,
// plus a mic dB meter. Layers: diesel/mixer rumble (brown noise), jackhammer bursts, angle grinder, reversing beeper.
export class SiteNoise {
  private ctx: AudioContext | null = null
  private master: GainNode | null = null
  private nodes: AudioNode[] = []
  private timers: number[] = []

  get running() { return this.ctx !== null }

  start(level = 0.6, fileUrl?: string) {
    const ctx = (this.ctx = new AudioContext())
    const master = (this.master = ctx.createGain())
    master.gain.value = level
    master.connect(ctx.destination)
    if (fileUrl) {
      const el = new Audio(fileUrl); el.loop = true; el.crossOrigin = 'anonymous'
      const src = ctx.createMediaElementSource(el); src.connect(master); el.play(); this.nodes.push(src)
      return
    }
    const noise = (kind: 'white' | 'brown') => {
      const len = ctx.sampleRate * 4, b = ctx.createBuffer(1, len, ctx.sampleRate), d = b.getChannelData(0)
      let last = 0
      for (let i = 0; i < len; i++) {
        const w = Math.random() * 2 - 1
        if (kind === 'brown') { last = (last + 0.02 * w) / 1.02; d[i] = last * 3.5 } else d[i] = w
      }
      const s = ctx.createBufferSource(); s.buffer = b; s.loop = true; s.start(); this.nodes.push(s); return s
    }
    // rumble
    const rumble = ctx.createGain(); rumble.gain.value = 0.55; noise('brown').connect(rumble).connect(master)
    // jackhammer: white noise gated at ~14 Hz in 2-4 s bursts
    const jhFilter = ctx.createBiquadFilter(); jhFilter.type = 'bandpass'; jhFilter.frequency.value = 900; jhFilter.Q.value = 0.7
    const jhGain = ctx.createGain(); jhGain.gain.value = 0
    noise('white').connect(jhFilter).connect(jhGain).connect(master)
    const lfo = ctx.createOscillator(); lfo.type = 'square'; lfo.frequency.value = 14
    const lfoGain = ctx.createGain(); lfoGain.gain.value = 0
    lfo.connect(lfoGain).connect(jhGain.gain); lfo.start(); this.nodes.push(lfo)
    const burst = () => {
      const t = ctx.currentTime, on = 2 + Math.random() * 2
      lfoGain.gain.setValueAtTime(0.45, t); lfoGain.gain.setValueAtTime(0, t + on)
      this.timers.push(window.setTimeout(burst, (on + 1 + Math.random() * 3) * 1000))
    }
    burst()
    // angle grinder: narrow band whine with slow wobble
    const gr = ctx.createBiquadFilter(); gr.type = 'bandpass'; gr.frequency.value = 3200; gr.Q.value = 8
    const grGain = ctx.createGain(); grGain.gain.value = 0.25
    noise('white').connect(gr).connect(grGain).connect(master)
    // reversing beeper: 1 kHz, 0.5 s on/off, now and then
    const beep = ctx.createOscillator(); beep.frequency.value = 1050
    const bGain = ctx.createGain(); bGain.gain.value = 0
    beep.connect(bGain).connect(master); beep.start(); this.nodes.push(beep)
    const beeper = () => {
      const t = ctx.currentTime
      for (let i = 0; i < 6; i++) { bGain.gain.setValueAtTime(0.12, t + i); bGain.gain.setValueAtTime(0, t + i + 0.5) }
      this.timers.push(window.setTimeout(beeper, 12000 + Math.random() * 8000))
    }
    this.timers.push(window.setTimeout(beeper, 4000))
  }

  setLevel(v: number) { if (this.master) this.master.gain.value = v }

  stop() {
    this.timers.forEach(clearTimeout); this.timers = []
    this.ctx?.close(); this.ctx = null; this.master = null; this.nodes = []
  }
}

/** Ambient level meter from the device mic (dBFS, relative). Used on the console to show the noise on video. */
export async function startMeter(onDb: (db: number) => void): Promise<() => void> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
  })
  const ctx = new AudioContext()
  const an = ctx.createAnalyser(); an.fftSize = 2048
  ctx.createMediaStreamSource(stream).connect(an)
  const buf = new Float32Array(an.fftSize)
  let raf = 0
  const tick = () => {
    an.getFloatTimeDomainData(buf)
    let s = 0; for (const v of buf) s += v * v
    const rms = Math.sqrt(s / buf.length)
    onDb(20 * Math.log10(Math.max(rms, 1e-6)))
    raf = requestAnimationFrame(tick)
  }
  tick()
  return () => { cancelAnimationFrame(raf); stream.getTracks().forEach((t) => t.stop()); ctx.close() }
}
