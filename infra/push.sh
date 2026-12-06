#!/usr/bin/env bash
# PM alerts with the tab closed + escalation (NEXT_PHASE 3.2). Run once after infra/scheduler.sh (needs the cron
# secret and Cloud Scheduler). Ask before running: it changes the live service.
#  1. VAPID key pair for Web Push -> Secret Manager (munshi-vapid-public / munshi-vapid-private) -> Cloud Run env
#  2. Cloud Scheduler job every 5 min -> POST /api/approvals/escalation-sweep (remind at 15 min, backup at 45 min)
set -euo pipefail
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-us-central1}"
SERVICE=munshi
SA="munshi-api@${PROJECT_ID}.iam.gserviceaccount.com"
HERE="$(cd "$(dirname "$0")" && pwd)"

if ! gcloud secrets describe munshi-vapid-private >/dev/null 2>&1; then
  # generate locally; the private key goes straight into Secret Manager and is never written to disk
  KEYS="$(cd "${HERE}/../backend" && uv run python - <<'PY'
import base64
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
k = ec.generate_private_key(ec.SECP256R1())
b = lambda x: base64.urlsafe_b64encode(x).rstrip(b"=").decode()
priv = k.private_numbers().private_value.to_bytes(32, "big")
pub = k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
print(b(pub), b(priv))
PY
)"
  printf '%s' "${KEYS%% *}" | gcloud secrets create munshi-vapid-public --data-file=- --replication-policy=automatic
  printf '%s' "${KEYS##* }" | gcloud secrets create munshi-vapid-private --data-file=- --replication-policy=automatic
fi
for s in munshi-vapid-public munshi-vapid-private; do
  gcloud secrets add-iam-policy-binding "$s" --member="serviceAccount:${SA}" --role=roles/secretmanager.secretAccessor >/dev/null
done
URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"
gcloud run services update "${SERVICE}" --region "${REGION}" \
  --update-secrets VAPID_PUBLIC_KEY=munshi-vapid-public:latest,VAPID_PRIVATE_KEY=munshi-vapid-private:latest \
  --update-env-vars "VAPID_SUBJECT=${URL}"

SECRET="$(gcloud secrets versions access latest --secret=munshi-cron-secret)"
ARGS=(--location="${REGION}" --schedule="*/5 * * * *" --time-zone="Asia/Kolkata" --http-method=POST
      --uri="${URL}/api/approvals/escalation-sweep" --headers="X-Cron-Secret=${SECRET}" --attempt-deadline=60s)
if gcloud scheduler jobs describe munshi-escalation --location="${REGION}" >/dev/null 2>&1; then
  gcloud scheduler jobs update http munshi-escalation "${ARGS[@]}"
else
  gcloud scheduler jobs create http munshi-escalation "${ARGS[@]}"
fi
echo "Push alerts on; escalation sweep every 5 min -> ${URL}/api/approvals/escalation-sweep"
