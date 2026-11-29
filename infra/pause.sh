#!/usr/bin/env bash
# Take the app offline (no public access, no AI spend) and stop the database. Nothing is deleted.
set -euo pipefail
REGION="${REGION:-us-central1}"
gcloud run services remove-iam-policy-binding munshi --region "$REGION" --member=allUsers --role=roles/run.invoker --quiet || true
gcloud run services update munshi --region "$REGION" --ingress=internal --min-instances=0 --quiet
gcloud sql instances patch munshi-db --activation-policy=NEVER --quiet
echo "Paused: public URL returns 404, Cloud SQL stopped."
