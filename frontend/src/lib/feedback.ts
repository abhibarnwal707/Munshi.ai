// F8: haptic + earcon feedback that survives 90 dB noise: the phone buzz tells the outcome without reading.
let ctx: AudioContext | null = null
function tone(freqs: number[], dur = 0.12, gap = 0.05) {
  ctx = ctx ?? new AudioContext()
  let t = ctx.currentTime
  for (const f of freqs) {
    const o = ctx.createOscillator(), g = ctx.createGain()
    o.frequency.value = f; o.type = 'sine'
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.35, t + 0.01)
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur)
    o.connect(g).connect(ctx.destination); o.start(t); o.stop(t + dur)
    t += dur + gap
  }
}
export type Outcome = 'posted' | 'pending' | 'blocked' | 'undo' | 'clarify' | 'your_turn' | 'working'
export function feedback(kind: Outcome) {
  const vib: Record<Outcome, number[]> = {
    posted: [80], pending: [80, 80, 80], blocked: [400], undo: [60, 60, 60, 60, 60], clarify: [40, 40],
    your_turn: [30, 40, 30], working: [],
  }
  const tones: Record<Outcome, number[]> = {
    posted: [880, 1320], pending: [880, 1320, 660], blocked: [330, 220], undo: [660, 440], clarify: [990],
    your_turn: [660, 990], working: [520, 520],
  }
  navigator.vibrate?.(vib[kind])
  try { tone(tones[kind]) } catch { /* audio blocked */ }
}
