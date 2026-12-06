#!/usr/bin/env bash
# One command to bring AI Munshi live for judging, after billing is linked to an OPEN billing account:
#   gcloud billing projects link munshi-ai-516211 --billing-account=<OPEN_ACCOUNT_ID>
#   bash infra/go_live.sh
# Starts the database, creates the pilot-link secret, deploys the latest code with one warm instance, opens public
# access, smoke-tests it and prints the links (supervisor, PM, console, real-voice recording page).
set -euo pipefail
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-us-central1}"
HERE="$(cd "$(dirname "$0")" && pwd)"

if [ "$(gcloud billing projects describe "${PROJECT_ID}" --format='value(billingEnabled)')" != "True" ]; then
  echo "Billing is not enabled on ${PROJECT_ID}. Link an open billing account first:"; gcloud billing accounts list; exit 1
fi
ACC="$(gcloud billing projects describe "${PROJECT_ID}" --format='value(billingAccountName)')"
if [ "$(gcloud billing accounts describe "${ACC##*/}" --format='value(open)')" != "True" ]; then
  echo "The linked billing account ${ACC##*/} is CLOSED. Link an open one:"; gcloud billing accounts list; exit 1
fi

gcloud secrets describe munshi-pilot-code >/dev/null 2>&1 || \
  python3 -c "import secrets;print(secrets.token_urlsafe(8),end='')" | \
  gcloud secrets create munshi-pilot-code --data-file=- --replication-policy=automatic
gcloud sql instances patch munshi-db --activation-policy=ALWAYS --quiet || true
bash "${HERE}/deploy.sh" 1
gcloud run services update munshi --region "${REGION}" --ingress=all --quiet
gcloud run services add-iam-policy-binding munshi --region "${REGION}" --member=allUsers --role=roles/run.invoker \
  --quiet >/dev/null
URL="$(gcloud run services describe munshi --region "${REGION}" --format='value(status.url)')"
for i in $(seq 1 20); do curl -sf "${URL}/api/health" >/dev/null && break; sleep 5; done
curl -s "${URL}/api/health"; echo
echo
echo "Supervisor : ${URL}/site"
echo "PM         : ${URL}/pm"
echo "Console    : ${URL}/console"
echo "Voice pilot: ${URL}/record?k=$(gcloud secrets versions access latest --secret=munshi-pilot-code)"
echo "Demo reset PIN: gcloud secrets versions access latest --secret=munshi-demo-pin"
echo "When done judging/recording: bash infra/pause.sh"
