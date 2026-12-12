// Spoken self-corrections in a transcript: "400 bag… nahi nahi, 380 bag" -> 400 is retracted, 380 replaces it.
// Pure text helper (no React) so it can be unit-tested with node --test.

export type Seg = { t: string; kind: 'plain' | 'struck' | 'fixed' }
export type Correction = { from: string; to: string }

// correction cue words: Hindi/Hinglish, Tamil/Tanglish, English (Latin, Devanagari and Tamil script)
const CUE = /(?:^|[^\p{L}])(nahi|nahin|nai|na|no|nope|sorry|matlab|galat|illa|illai|ille|alla|wait|actually|scratch that|नहीं|नही|ना|सॉरी|मतलब|गलत|இல்ல|இல்லை|சாரி)(?=$|[^\p{L}])/iu
const NUM = /\d+(?:,\d{2,3})*/g
const MAX_GAP = 40 // characters between the retracted number and its replacement

const digitsOf = (s: string) => s.replace(/,/g, '')

/** Pairs of (retracted, replacement) numbers in reading order. */
export function findCorrections(text: string): Correction[] {
  const nums = [...text.matchAll(NUM)].map((m) => ({ v: m[0], at: m.index!, end: m.index! + m[0].length }))
  const out: Correction[] = []
  for (let i = 0; i + 1 < nums.length; i++) {
    const a = nums[i], b = nums[i + 1]
    const gap = text.slice(a.end, b.at)
    if (gap.length > MAX_GAP || !CUE.test(gap)) continue
    if (digitsOf(a.v) === digitsOf(b.v)) continue
    out.push({ from: digitsOf(a.v), to: digitsOf(b.v) })
  }
  return out
}

/** Split a transcript into plain / struck (retracted number) / fixed (its replacement) segments. */
export function markCorrections(text: string): Seg[] {
  const nums = [...text.matchAll(NUM)].map((m) => ({ v: m[0], at: m.index!, end: m.index! + m[0].length }))
  const kind = new Map<number, Seg['kind']>()
  for (let i = 0; i + 1 < nums.length; i++) {
    const a = nums[i], b = nums[i + 1]
    const gap = text.slice(a.end, b.at)
    if (gap.length <= MAX_GAP && CUE.test(gap) && digitsOf(a.v) !== digitsOf(b.v)) {
      kind.set(i, 'struck')
      kind.set(i + 1, 'fixed')
    }
  }
  if (!kind.size) return [{ t: text, kind: 'plain' }]
  const segs: Seg[] = []
  let pos = 0
  nums.forEach((n, i) => {
    const k = kind.get(i)
    if (!k) return
    if (n.at > pos) segs.push({ t: text.slice(pos, n.at), kind: 'plain' })
    segs.push({ t: n.v, kind: k })
    pos = n.end
  })
  if (pos < text.length) segs.push({ t: text.slice(pos), kind: 'plain' })
  return segs
}
