// 24 kHz PCM16 playback with a ring buffer; {cmd:'flush'} drops queued audio instantly on barge-in.
class Playback extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(24000 * 120);
    this.w = 0; this.r = 0; this.playing = false;
    this.port.onmessage = (e) => {
      const d = e.data;
      if (d && d.cmd === 'flush') { this.r = this.w; this.report(false); return; }
      const pcm = new Int16Array(d);
      for (let i = 0; i < pcm.length; i++) {
        this.buf[this.w] = pcm[i] / 32768;
        this.w = (this.w + 1) % this.buf.length;
        if (this.w === this.r) this.r = (this.r + 1) % this.buf.length; // overflow: drop oldest
      }
    };
  }
  report(p) { if (p !== this.playing) { this.playing = p; this.port.postMessage({ playing: p }); } }
  process(_, outputs) {
    const out = outputs[0][0];
    let any = false;
    for (let i = 0; i < out.length; i++) {
      if (this.r !== this.w) { out[i] = this.buf[this.r]; this.r = (this.r + 1) % this.buf.length; any = true; }
      else out[i] = 0;
    }
    this.report(any);
    return true;
  }
}
registerProcessor('playback', Playback);
