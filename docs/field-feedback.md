# Field pilot: real supervisors (template, fill in from real sessions only)

> Status: **not run yet.** Nothing below is a result until real people have used it. Recordings stay out of git
> (`eval/audio/` is ignored); store consented files in the GCS bucket.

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

## Results (fill in)
| Speaker (anonymised) | Language | Phone | Prompts | First-pass number accuracy | After read-back | False commits |
|---|---|---|---|---|---|---|
| S1 | | | | TBD | TBD | TBD |

## What broke (fill in, one row per issue)
| # | What happened | Where (speech / VAD / matching / rules / UI) | Severity | Fix / decision |
|---|---|---|---|---|
| 1 | | | | |

## Quotes and observations
- TBD
