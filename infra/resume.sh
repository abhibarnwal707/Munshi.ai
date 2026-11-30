#!/usr/bin/env bash
# Bring the app back online (Cloud SQL start takes ~1-2 min).
set -euo pipefail
REGION="${REGION:-us-central1}"
gcloud sql instances patch munshi-db --activation-policy=ALWAYS --quiet || echo "(database start already in progress)"
gcloud run services update munshi --region "$REGION" --ingress=all --quiet
gcloud run services add-iam-policy-binding munshi --region "$REGION" --member=allUsers --role=roles/run.invoker --quiet >/dev/null
echo "Resumed: $(gcloud run services describe munshi --region "$REGION" --format='value(status.url)')"
echo "To ship the latest code (needs the database running): bash infra/deploy.sh"
