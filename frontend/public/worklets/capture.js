// Mic capture: resample the context rate (usually 48 kHz) to 16 kHz mono PCM16, emit 50 ms frames + RMS level.
class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.frame = new Int16Array(800); // 50 ms @ 16 kHz (docs: 50-100 ms chunks)
    this.n = 0;
    this.pos = 0; // fractional read position into the incoming stream
    this.sumSq = 0;
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    // linear-interpolation resampler
    while (this.pos < ch.length - 1) {
      const i = Math.floor(this.pos), f = this.pos - i;
      const s = ch[i] * (1 - f) + ch[i + 1] * f;
      this.sumSq += s * s;
      const v = Math.max(-1, Math.min(1, s));
      this.frame[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff;
      if (this.n === this.frame.length) {
        const rms = Math.sqrt(this.sumSq / this.frame.length);
        const buf = this.frame.slice().buffer;
        this.port.postMessage({ pcm: buf, rms, t: currentTime }, [buf]);
        this.n = 0; this.sumSq = 0;
      }
      this.pos += this.ratio;
    }
    this.pos -= ch.length;
    return true;
  }
}
registerProcessor('capture', Capture);
