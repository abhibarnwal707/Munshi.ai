#!/usr/bin/env bash
# Cloud SQL: database + user + DATABASE_URL secret (password generated, never printed or committed).
set -euo pipefail
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-us-central1}"
INSTANCE=munshi-db
gcloud sql databases describe munshi --instance="${INSTANCE}" >/dev/null 2>&1 || \
  gcloud sql databases create munshi --instance="${INSTANCE}"
PASS="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
gcloud sql users create munshi --instance="${INSTANCE}" --password="${PASS}" 2>/dev/null || \
  gcloud sql users set-password munshi --instance="${INSTANCE}" --password="${PASS}"
URL="postgresql+asyncpg://munshi:${PASS}@/munshi?host=/cloudsql/${PROJECT_ID}:${REGION}:${INSTANCE}"
if gcloud secrets describe munshi-db-url >/dev/null 2>&1; then
  printf '%s' "${URL}" | gcloud secrets versions add munshi-db-url --data-file=-
else
  printf '%s' "${URL}" | gcloud secrets create munshi-db-url --data-file=- --replication-policy=automatic
fi
gcloud secrets add-iam-policy-binding munshi-db-url \
  --member="serviceAccount:munshi-api@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role=roles/secretmanager.secretAccessor >/dev/null
echo "DB ready; secret munshi-db-url updated."
# token-signing key for account logins (never in env files or git)
gcloud secrets describe munshi-auth-secret >/dev/null 2>&1 || \
  python3 -c "import secrets;print(secrets.token_urlsafe(48),end='')" | \
  gcloud secrets create munshi-auth-secret --data-file=- --replication-policy=automatic
gcloud secrets add-iam-policy-binding munshi-auth-secret \
  --member="serviceAccount:munshi-api@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role=roles/secretmanager.secretAccessor >/dev/null
echo "Stop when idle:  gcloud sql instances patch ${INSTANCE} --activation-policy=NEVER"
echo "Start again:     gcloud sql instances patch ${INSTANCE} --activation-policy=ALWAYS"
