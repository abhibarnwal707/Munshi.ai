#!/usr/bin/env bash
# Build with Cloud Build and deploy to Cloud Run (WebSockets: 60-min timeout, session affinity).
# Prereqs: infra/setup.sh ran; Cloud SQL instance munshi-db + secret munshi-db-url exist (infra/db.sh).
# Usage: bash infra/deploy.sh [min_instances]   (use 1 only on demo day)
# max-instances=1: live sessions, the event bus and approval fan-out are in process memory (docs/architecture.md).
# Needs secret munshi-demo-pin (random, not the GRN number):
#   python3 -c "import secrets;print(secrets.token_urlsafe(12),end='')" | gcloud secrets create munshi-demo-pin --data-file=-
set -euo pipefail
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-us-central1}"
SERVICE=munshi
REPO=munshi
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/munshi:$(git rev-parse --short HEAD)"
SA="munshi-api@${PROJECT_ID}.iam.gserviceaccount.com"
MIN="${1:-0}"

gcloud artifacts repositories describe "${REPO}" --location="${REGION}" >/dev/null 2>&1 || \
  gcloud artifacts repositories create "${REPO}" --repository-format=docker --location="${REGION}"

gcloud builds submit --tag "${IMAGE}" --region="${REGION}" .

# optional secrets: only wired in if they exist (scheduler.sh / push.sh / the pilot code create them)
EXTRA=""
for pair in CRON_SECRET=munshi-cron-secret VAPID_PUBLIC_KEY=munshi-vapid-public VAPID_PRIVATE_KEY=munshi-vapid-private PILOT_CODE=munshi-pilot-code; do
  gcloud secrets describe "${pair#*=}" >/dev/null 2>&1 && EXTRA="${EXTRA},${pair}:latest"
done

gcloud run deploy "${SERVICE}" --image "${IMAGE}" --region "${REGION}" --service-account "${SA}" \
  --allow-unauthenticated --timeout=3600 --session-affinity --concurrency=40 \
  --min-instances="${MIN}" --max-instances=1 --cpu=1 --memory=1Gi --no-cpu-throttling \
  --add-cloudsql-instances "${PROJECT_ID}:${REGION}:munshi-db" \
  --set-secrets "DATABASE_URL=munshi-db-url:latest,AUTH_SECRET=munshi-auth-secret:latest,DEMO_PASSWORD=munshi-demo-password:latest,PM_SIGNUP_CODE=munshi-pm-code:latest,DEMO_PIN=munshi-demo-pin:latest${EXTRA}" \
  --update-env-vars "DEMO_MODE=true,VERTEX_SEARCH_ENGINE=projects/${PROJECT_ID}/locations/global/collections/default_collection/engines/munshi-contracts-search,GOOGLE_CLOUD_PROJECT=${PROJECT_ID},GOOGLE_CLOUD_LOCATION=${REGION},GOOGLE_GENAI_USE_VERTEXAI=true,PHOTO_STORE=gcs,PUBSUB_ENABLED=true,FIRESTORE_ENABLED=true,BIGQUERY_ENABLED=true,DLP_ENABLED=true,TRACING_ENABLED=true,ANALYST_SA_PUNE=analyst-pnq@${PROJECT_ID}.iam.gserviceaccount.com,ANALYST_SA_CHENNAI=analyst-maa@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)'
