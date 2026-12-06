#!/usr/bin/env bash
# Pull the real-voice pilot clips recorded at /record?k=<pilot code> and turn them into eval cases.
#   bash eval/fetch_pilot.sh            -> eval/record/pilot/*.wav -> eval/testset/cases_real.jsonl
# Then: uv run --project backend python eval/run_eval.py --cases eval/testset/cases_real.jsonl --split all \
#         --subset full --snr clean,10,5 --label real
set -euo pipefail
cd "$(dirname "$0")/.."
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
mkdir -p eval/record/pilot
gcloud storage cp "gs://${PROJECT_ID}-media/pilot/*.wav" eval/record/pilot/ 2>/dev/null || echo "(no clips in the bucket yet)"
ls eval/record/pilot | wc -l | xargs echo "clips:"
uv run --project backend python eval/import_real.py eval/record/pilot
