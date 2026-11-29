#!/usr/bin/env bash
# One-time GCP setup for AI Munshi. Idempotent: safe to re-run.
# Usage: PROJECT_ID=munshi-ai-516211 REGION=us-central1 bash infra/setup.sh
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-us-central1}"
BUCKET="${GCS_BUCKET:-${PROJECT_ID}-media}"
TOPIC="${PUBSUB_TOPIC:-munshi-exceptions}"
DATASET="${BQ_DATASET:-munshi}"
SA_NAME="munshi-api"
SA="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

echo "==> Project ${PROJECT_ID}, region ${REGION}"
gcloud config set project "${PROJECT_ID}" >/dev/null

echo "==> Enabling APIs"
gcloud services enable \
  aiplatform.googleapis.com run.googleapis.com sqladmin.googleapis.com firestore.googleapis.com \
  pubsub.googleapis.com storage.googleapis.com bigquery.googleapis.com secretmanager.googleapis.com \
  cloudbuild.googleapis.com artifactregistry.googleapis.com texttospeech.googleapis.com \
  logging.googleapis.com cloudtrace.googleapis.com

echo "==> Service account ${SA}"
gcloud iam service-accounts describe "${SA}" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "${SA_NAME}" --display-name="AI Munshi API (Cloud Run)"
for role in roles/aiplatform.user roles/cloudsql.client roles/datastore.user roles/pubsub.publisher \
            roles/bigquery.dataEditor roles/bigquery.jobUser roles/logging.logWriter roles/cloudtrace.agent \
            roles/secretmanager.secretAccessor; do
  for attempt in 1 2 3 4 5 6; do  # new SAs take a few seconds to propagate
    gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="serviceAccount:${SA}" --role="${role}" \
      --condition=None --quiet >/dev/null 2>&1 && break
    sleep 5
  done
done

echo "==> Cloud Build runs as the default compute SA on new projects: let it build"
PN="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"
gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="serviceAccount:${PN}-compute@developer.gserviceaccount.com" \
  --role=roles/cloudbuild.builds.builder --condition=None --quiet >/dev/null

echo "==> Bucket gs://${BUCKET}"
gcloud storage buckets describe "gs://${BUCKET}" >/dev/null 2>&1 || \
  gcloud storage buckets create "gs://${BUCKET}" --location="${REGION}" --uniform-bucket-level-access
gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" --member="serviceAccount:${SA}" \
  --role=roles/storage.objectAdmin >/dev/null

echo "==> Firestore (native)"
gcloud firestore databases describe --database="(default)" >/dev/null 2>&1 || \
  gcloud firestore databases create --location="${REGION}" --type=firestore-native

echo "==> Pub/Sub topic ${TOPIC}"
gcloud pubsub topics describe "${TOPIC}" >/dev/null 2>&1 || gcloud pubsub topics create "${TOPIC}"

echo "==> BigQuery dataset ${DATASET}"
bq --location=US show "${PROJECT_ID}:${DATASET}" >/dev/null 2>&1 || \
  bq --location=US mk --dataset --description "AI Munshi metrics and eval" "${PROJECT_ID}:${DATASET}"

echo "==> Done. Budget alerts: set in the console (Billing > Budgets): ₹9,000 budget, alerts at 50/67/80/100%."
