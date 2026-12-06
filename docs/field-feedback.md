# Field pilot: real supervisors (template, fill in from real sessions only)

> Status: **recordings pilot run on 2026-12-06** (2 speakers, 60 clips via `/record`). The 10-minute live-session
> part (step 4) has not been run yet. Recordings stay out of git (`eval/audio/`, `eval/record/pilot/` are ignored);
> consented files are in the GCS bucket. Speakers are pseudonymised (S1, S2) in everything committed.

## How to run the pilot (2–3 evenings)
1. Recruit 2–3 people who work on or around construction sites (supervisor, storekeeper, contractor), ideally one
   Hindi and one Tamil speaker. Get verbal consent for recording and for using it in this evaluation.
2. **Recordings:** each person reads the entry prompts in `eval/record/PROMPTS.md` on their own phone, once indoors
   and 5–10 prompts outdoors near traffic or a site. Name the files `<name>_<id>_<quiet|noisy>.m4a`.
3. **Import + eval:**
   ```bash
   uv run --project backend python eval/import_real.py ~/Downloads/munshi-recordings
   uv run --project backend python eval/run_eval.py --cases eval/testset/cases_real.jsonl --snr clean,10,5 --label real
   uv run --project backend python eval/report.py eval/results/run-*-real
   uv run --project backend python backend/scripts/load_eval_results.py eval/results/run-*-real   # -> BigQuery
   ```
   Only the first utterance of each case is the real voice; follow-up replies are TTS (labelled).
4. **Live session:** give each person the `/site` app on their phone for 10 minutes with a few made-up deliveries.
   Watch, don't help. Note every hesitation.

## Results
Runs `eval/results/run-20261206-175318-real-as-recorded` (all 60 clips as recorded) and
`eval/results/run-20261206-180127-real-quiet-plus-noise` (the 29 quiet clips + construction noise at 10 and 5 dB).
Wilson 95% CIs; full table in [`eval-report.md`](eval-report.md#real-voices-pilot). Only the first utterance is a
real voice; follow-ups ("haan", corrections) are synthetic.

| Speaker | Phone | Clips (quiet / real noise) | Scored runs | First-pass number accuracy | After read-back | False commits |
|---|---|---|---|---|---|---|
| S1 | own phone | 1 / 29 | 32 | 95.3% [87.1, 98.4] | 100.0% [94.3, 100.0] | 0 |
| S2 | own phone | 28 / 2 | 86 | 98.3% [95.0, 99.4] | 93.0% [88.2, 96.0] | **1** |

The "quiet + added noise" condition is almost entirely S2 (28 of 29 quiet clips), so it says little about speaker variety.

## What broke
| # | What happened | Where | Severity | Fix / decision |
|---|---|---|---|---|
| 1 | **False commit** `real-S2-H12-quiet` at 5 dB: Munshi read back "6 mistri aur 42 helpers"; the simulated correction "Nahi, 42 hai" was heard by speech recognition as only "हां।", and the guard (which acts on the user's transcript) committed the attendance. | speech + guard | High | Reported as is. Candidate fixes, not built: require the HAAN tap after two unheard re-asks; read back an explicit total ("kul 48") for attendance. |
| 2 | The prompt "42 mazdoor aaye, 6 mistri" is ambiguous (42 total, or 42 + 6). The ground truth says 42 total; Munshi read it as 48. | test set | Medium | Reword the prompt for the next pilot; keep this run's scoring unchanged. |
| 3 | 5 entries never committed: the synthetic "haan"/correction follow-up was not transcribed in added noise (3 at 5 dB, 2 at 10 dB). No wrong value was posted. | speech (follow-ups) | Medium | Same lever as the synthetic failures: HAAN tap on screen. |
| 4 | Harness sent a challan correction (`fix_challan`) to an attendance case. | eval harness | Low | Harness fix pending; does not change the scoring of the first utterance. |

## Observations
- Real voices recorded in real background noise (S1, 29 clips): every committed number was right after read-back.
- First-pass number accuracy on real voices (97.5% [94.6, 98.8] over 118 runs) is in line with the synthetic test split (96.4% [94.3, 97.8]).
