#!/usr/bin/env bash
# Daily bilingual site report at 19:00 IST (NEXT_PHASE 3.4) via Cloud Scheduler -> POST /api/reports/daily/run.
# Creates a random cron secret in Secret Manager, gives it to the Cloud Run service, and creates the job.
# Costs: Cloud Scheduler (3 free jobs per billing account) + one Flash call per site per day.
# Usage: bash infra/scheduler.sh        (run once, after infra/deploy.sh; ask before running: it changes the service)
set -euo pipefail
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-us-central1}"
SERVICE=munshi
SA="munshi-api@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud services enable cloudscheduler.googleapis.com
if ! gcloud secrets describe munshi-cron-secret >/dev/null 2>&1; then
  python3 -c "import secrets;print(secrets.token_urlsafe(24),end='')" | \
    gcloud secrets create munshi-cron-secret --data-file=- --replication-policy=automatic
fi
gcloud secrets add-iam-policy-binding munshi-cron-secret --member="serviceAccount:${SA}" \
  --role=roles/secretmanager.secretAccessor >/dev/null
gcloud run services update "${SERVICE}" --region "${REGION}" --update-secrets CRON_SECRET=munshi-cron-secret:latest

URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"
SECRET="$(gcloud secrets versions access latest --secret=munshi-cron-secret)"
ARGS=(--location="${REGION}" --schedule="0 19 * * *" --time-zone="Asia/Kolkata" --http-method=POST
      --uri="${URL}/api/reports/daily/run" --headers="X-Cron-Secret=${SECRET}" --attempt-deadline=300s)
if gcloud scheduler jobs describe munshi-daily-report --location="${REGION}" >/dev/null 2>&1; then
  gcloud scheduler jobs update http munshi-daily-report "${ARGS[@]}"
else
  gcloud scheduler jobs create http munshi-daily-report "${ARGS[@]}"
fi
# daily retention: old transcripts and offline recordings (docs/security.md), plus bucket lifecycle rules
RARGS=(--location="${REGION}" --schedule="30 2 * * *" --time-zone="Asia/Kolkata" --http-method=POST
       --uri="${URL}/api/maintenance/retention" --headers="X-Cron-Secret=${SECRET}" --attempt-deadline=300s)
if gcloud scheduler jobs describe munshi-retention --location="${REGION}" >/dev/null 2>&1; then
  gcloud scheduler jobs update http munshi-retention "${RARGS[@]}"
else
  gcloud scheduler jobs create http munshi-retention "${RARGS[@]}"
fi
gcloud storage buckets update "gs://${PROJECT_ID}-media" --lifecycle-file="$(dirname "$0")/retention.json"
echo "Daily report job: 19:00 Asia/Kolkata -> ${URL}/api/reports/daily/run"
