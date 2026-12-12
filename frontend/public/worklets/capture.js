// Mic capture -> 16 kHz mono PCM16 in 50 ms frames, plus an RMS level for the client VAD.
//
// If the AudioContext already runs at 16 kHz (live.ts asks for that, and the browser then resamples with a proper
// band-limited filter), samples pass straight through. Otherwise this worklet resamples itself:
//   1. a windowed-sinc low-pass FIR (cutoff 7 kHz) so grinder / beeper energy above 8 kHz can't alias into speech,
//   2. linear interpolation that carries the last sample across process() calls, so the read position never goes
//      below the start of the block (the old version read ch[-1] at 44.1 kHz and produced NaN).
const OUT_RATE = 16000;
const CUTOFF_HZ = 7000;

function designLowpass(inRate) {
  const ratio = inRate / OUT_RATE;
  const taps = 2 * Math.round(10 * ratio) + 1; // more taps at higher input rates keep the transition band narrow
  const fc = CUTOFF_HZ / inRate;
  const mid = (taps - 1) / 2;
  const h = new Float32Array(taps);
  let sum = 0;
  for (let k = 0; k < taps; k++) {
    const x = k - mid;
    const sinc = x === 0 ? 2 * fc : Math.sin(2 * Math.PI * fc * x) / (Math.PI * x);
    const w = 0.54 - 0.46 * Math.cos((2 * Math.PI * k) / (taps - 1)); // Hamming
    h[k] = sinc * w;
    sum += h[k];
  }
  for (let k = 0; k < taps; k++) h[k] /= sum; // unity gain at DC
  return h;
}

class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / OUT_RATE;
    this.passthrough = Math.abs(this.ratio - 1) < 1e-6;
    this.frame = new Int16Array(800); // 50 ms @ 16 kHz
    this.n = 0;
    this.sumSq = 0;
    this.pos = 0; // read position in the current filtered block; -1 means "the carried-over previous sample"
    this.prev = 0;
    if (!this.passthrough) {
      this.h = designLowpass(sampleRate);
      this.hist = new Float32Array(this.h.length - 1); // FIR state across blocks
      this.y = new Float32Array(0);
    }
    // {cmd:'flush'}: send the partial frame now (hold-to-talk release), so the last syllable isn't left behind
    if (this.port) this.port.onmessage = (e) => { if (e.data && e.data.cmd === 'flush') this.flushFrame(); };
  }

  flushFrame() {
    if (this.n === 0) return;
    let rms = Math.sqrt(this.sumSq / this.n);
    if (!Number.isFinite(rms)) rms = 0;
    const buf = this.frame.slice(0, this.n).buffer;
    this.port.postMessage({ pcm: buf, rms, t: currentTime, partial: true }, [buf]);
    this.n = 0;
    this.sumSq = 0;
  }

  emit(s) {
    if (!Number.isFinite(s)) s = 0;
    this.sumSq += s * s;
    const v = Math.max(-1, Math.min(1, s));
    this.frame[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff;
    if (this.n === this.frame.length) {
      let rms = Math.sqrt(this.sumSq / this.frame.length);
      if (!Number.isFinite(rms)) rms = 0;
      const buf = this.frame.slice().buffer;
      this.port.postMessage({ pcm: buf, rms, t: currentTime }, [buf]);
      this.n = 0;
      this.sumSq = 0;
    }
  }

  filter(ch) {
    const h = this.h, hist = this.hist, L = ch.length, T = h.length;
    if (this.y.length !== L) this.y = new Float32Array(L);
    const y = this.y;
    for (let i = 0; i < L; i++) {
      let acc = 0;
      // y[i] = sum_k h[k] * x[i-k]; x[j<0] comes from hist (last T-1 inputs of the previous block)
      for (let k = 0; k < T; k++) {
        const j = i - k;
        const x = j >= 0 ? ch[j] : hist[hist.length + j];
        acc += h[k] * (Number.isFinite(x) ? x : 0);
      }
      y[i] = acc;
    }
    // keep the last T-1 input samples for the next block
    if (L >= hist.length) hist.set(ch.subarray(L - hist.length));
    else { hist.copyWithin(0, L); hist.set(ch, hist.length - L); }
    return y;
  }

  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch || ch.length === 0) return true;
    if (this.passthrough) {
      for (let i = 0; i < ch.length; i++) this.emit(ch[i]);
      return true;
    }
    const y = this.filter(ch);
    const L = y.length;
    while (this.pos < L - 1) {
      const i = Math.floor(this.pos), f = this.pos - i;
      const a = i < 0 ? this.prev : y[i];
      this.emit(a * (1 - f) + y[i + 1] * f);
      this.pos += this.ratio;
    }
    this.pos -= L; // >= -1 by construction
    this.prev = y[L - 1];
    return true;
  }
}
registerProcessor('capture', Capture);
