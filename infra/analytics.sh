#!/usr/bin/env bash
# Analytics + governance layer: DLP API, analyst service accounts, DLP key, BigQuery tables/views/row policies,
# and the Pub/Sub -> BigQuery subscription for live events. Idempotent.
set -euo pipefail
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
OWNER="$(gcloud config get-value account 2>/dev/null)"
BACKEND_SA="munshi-api@${PROJECT_ID}.iam.gserviceaccount.com"
PN="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"

gcloud services enable dlp.googleapis.com iamcredentials.googleapis.com bigquery.googleapis.com

echo "==> analyst service accounts (read-only, one per site)"
for site in pnq maa; do
  SA="analyst-${site}@${PROJECT_ID}.iam.gserviceaccount.com"
  gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 || \
    gcloud iam service-accounts create "analyst-${site}" --display-name="Munshi analyst (${site}, read-only)"
  sleep 3
  gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:${SA}" \
    --role=roles/bigquery.jobUser --condition=None --quiet >/dev/null
  # the backend (and you, for local runs) may impersonate the analyst SA; nothing else can
  for who in "serviceAccount:${BACKEND_SA}" "user:${OWNER}"; do
    gcloud iam service-accounts add-iam-policy-binding "$SA" --member="$who" \
      --role=roles/iam.serviceAccountTokenCreator --quiet >/dev/null
  done
done

echo "==> backend may call Sensitive Data Protection"
gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:${BACKEND_SA}" \
  --role=roles/dlp.user --condition=None --quiet >/dev/null

echo "==> DLP tokenization key (Secret Manager; never in git)"
gcloud secrets describe munshi-dlp-key >/dev/null 2>&1 || \
  python3 -c "import base64,secrets;print(base64.b64encode(secrets.token_bytes(32)).decode(),end='')" | \
  gcloud secrets create munshi-dlp-key --data-file=- --replication-policy=automatic
gcloud secrets add-iam-policy-binding munshi-dlp-key --member="serviceAccount:${BACKEND_SA}" \
  --role=roles/secretmanager.secretAccessor >/dev/null

echo "==> BigQuery datasets, tables, views, row-level security"
(cd "$(dirname "$0")/../backend" && uv run python scripts/analytics_setup.py --owner "$OWNER")

echo "==> Pub/Sub -> BigQuery subscription for live events"
gcloud pubsub topics describe munshi-events >/dev/null 2>&1 || gcloud pubsub topics create munshi-events
bq add-iam-policy-binding --member="serviceAccount:service-${PN}@gcp-sa-pubsub.iam.gserviceaccount.com" \
  --role=roles/bigquery.dataEditor "${PROJECT_ID}:munshi_raw.events" >/dev/null 2>&1 || true
gcloud pubsub subscriptions describe munshi-events-bq >/dev/null 2>&1 || \
  gcloud pubsub subscriptions create munshi-events-bq --topic=munshi-events \
    --bigquery-table="${PROJECT_ID}:munshi_raw.events" --use-table-schema --write-metadata --drop-unknown-fields
echo "Done."
