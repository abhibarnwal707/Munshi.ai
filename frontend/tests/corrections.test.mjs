// node --test: spoken self-corrections are found in Hinglish, Hindi script, Tanglish and English transcripts.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { findCorrections, markCorrections } from '../src/lib/corrections.ts'

const cases = [
  ['Ambuja ka truck aaya hai, 400 bag… nahi nahi, 380 bag, challan 4471', [{ from: '400', to: '380' }]],
  ['ruko, challan 4471 nahi 4417 hai', [{ from: '4471', to: '4417' }]],
  ['बालाजी से 5500 नहीं, नहीं 5008 आया है। चालान नंबर 4274', [{ from: '5500', to: '5008' }]],
  ['250 bag illa, 240 bag', [{ from: '250', to: '240' }]],
  ['250 மூட்டை இல்ல 240', [{ from: '250', to: '240' }]],
  ['300 bags, sorry, 280 bags, challan 6620', [{ from: '300', to: '280' }]],
  ['1,200 no 1,100 kg', [{ from: '1200', to: '1100' }]],
  // no cue word, or the cue is far away: not a correction
  ['380 bag cement, challan 4417', []],
  ['380 bag cement aaya, aur sab theek hai lekin ek bag phata hua tha nahi 4417', []],
  // "Nahi" with no number before it is a plain no
  ['nahi, 380 hai', []],
  // same number repeated is not a correction
  ['380 nahi nahi 380', []],
  // words that merely contain a cue ("Nainital", "nothing") don't count
  ['400 Nainital road 380', []],
]

for (const [text, want] of cases) {
  test(`corrections: ${text}`, () => assert.deepEqual(findCorrections(text), want))
}

test('markCorrections splits struck and fixed numbers', () => {
  const segs = markCorrections('400 bag… nahi nahi, 380 bag')
  assert.deepEqual(segs.map((s) => [s.t, s.kind]), [['400', 'struck'], [' bag… nahi nahi, ', 'plain'], ['380', 'fixed'], [' bag', 'plain']])
  assert.deepEqual(markCorrections('no numbers here'), [{ t: 'no numbers here', kind: 'plain' }])
})

test('a trailing comma is not part of the number', () => {
  assert.deepEqual(markCorrections('400, nahi, 380, challan 4417').map((s) => s.t), ['400', ', nahi, ', '380', ', challan 4417'])
})
