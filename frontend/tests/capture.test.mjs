// Runs the real capture worklet in Node with stubbed AudioWorklet globals: node --test tests/
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const SRC = readFileSync(new URL('../public/worklets/capture.js', import.meta.url), 'utf8')

function run(rate, gen, seconds = 1, block = 128) {
  let Proc = null
  const out = []
  const levels = []
  class AudioWorkletProcessor { constructor() { this.port = { postMessage: (m) => { out.push(new Int16Array(m.pcm)); levels.push(m.rms) } } } }
  new Function('AudioWorkletProcessor', 'registerProcessor', 'sampleRate', 'currentTime', SRC)(
    AudioWorkletProcessor, (_n, cls) => { Proc = cls }, rate, 0)
  const p = new Proc()
  const total = Math.round(rate * seconds)
  for (let s = 0; s < total; s += block) {
    const ch = new Float32Array(Math.min(block, total - s))
    for (let i = 0; i < ch.length; i++) ch[i] = gen((s + i) / rate)
    p.process([[ch]])
  }
  const pcm = new Float32Array(out.reduce((n, a) => n + a.length, 0))
  let k = 0
  for (const a of out) for (const v of a) pcm[k++] = v / 32768
  return { pcm, levels }
}

const rms = (x, from = 800) => Math.sqrt(x.slice(from).reduce((s, v) => s + v * v, 0) / (x.length - from))
function freq(x) { // zero crossings of the steady-state part
  let z = 0
  for (let i = 801; i < x.length; i++) if ((x[i - 1] < 0) !== (x[i] < 0)) z++
  return z / 2 / ((x.length - 801) / 16000)
}

for (const rate of [16000, 44100, 48000, 96000]) {
  test(`1 kHz sine at ${rate} Hz -> 16 kHz: no NaN, right length, frequency and level`, () => {
    const { pcm, levels } = run(rate, (t) => 0.5 * Math.sin(2 * Math.PI * 1000 * t), 2)
    assert.ok(pcm.every(Number.isFinite) && levels.every(Number.isFinite), 'NaN in output')
    assert.ok(Math.abs(pcm.length - 32000) <= 800, `length ${pcm.length}`)
    assert.ok(Math.abs(freq(pcm) - 1000) < 20, `freq ${freq(pcm)}`)
    assert.ok(Math.abs(rms(pcm) - 0.5 / Math.SQRT2) < 0.02, `rms ${rms(pcm)}`)
  })
}

for (const rate of [44100, 48000, 96000]) {
  test(`12 kHz tone at ${rate} Hz is filtered out instead of aliasing into the speech band`, () => {
    const { pcm } = run(rate, (t) => 0.5 * Math.sin(2 * Math.PI * 12000 * t), 1)
    assert.ok(rms(pcm) < 0.5 / Math.SQRT2 * 0.05, `alias rms ${rms(pcm)}`)
  })
}

test('odd block sizes and a NaN input sample do not poison the stream', () => {
  const { pcm, levels } = run(44100, (t) => (Math.abs(t - 0.5) < 1e-5 ? NaN : 0.3 * Math.sin(2 * Math.PI * 440 * t)), 1, 97)
  assert.ok(pcm.every(Number.isFinite) && levels.every(Number.isFinite))
})

test('flush sends the partial frame (hold-to-talk release keeps the last syllable)', () => {
  let Proc = null
  const out = []
  class AudioWorkletProcessor { constructor() { this.port = { postMessage: (m) => out.push(m) } } }
  new Function('AudioWorkletProcessor', 'registerProcessor', 'sampleRate', 'currentTime', SRC)(
    AudioWorkletProcessor, (_n, cls) => { Proc = cls }, 16000, 0)
  const p = new Proc()
  p.process([[new Float32Array(1000).fill(0.1)]]) // 1 full frame (800) + 200 left over
  assert.equal(out.length, 1)
  p.port.onmessage({ data: { cmd: 'flush' } })
  assert.equal(out.length, 2)
  assert.equal(new Int16Array(out[1].pcm).length, 200)
  assert.equal(out[1].partial, true)
  p.port.onmessage({ data: { cmd: 'flush' } }) // nothing pending: no empty frame
  assert.equal(out.length, 2)
})
