#!/usr/bin/env bash
# Deploy "Ask Munshi" (the governed BigQuery analyst agent) to Vertex AI Agent Engine, one instance per site.
# This is the deployment Gemini Enterprise registers agents from: after it, an admin with a Gemini Enterprise
# licence adds the agent in Gemini Enterprise -> Agents -> Add agent -> "Agent Engine" and picks this instance.
# Usage: bash infra/agent_engine.sh [PNQ-B|MAA-C]   (needs billing; the agent's SA is the per-site analyst SA)
set -euo pipefail
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-us-central1}"
SITE="${1:-PNQ-B}"
SA="analyst-$([ "$SITE" = "MAA-C" ] && echo maa || echo pnq)@${PROJECT_ID}.iam.gserviceaccount.com"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILD="$(mktemp -d)/ask_munshi"
cp -R "${ROOT}/agent_engine/ask_munshi" "${BUILD}"
cp -R "${ROOT}/backend/app" "${BUILD}/app"           # the agent imports the app's analyst + guardrails
cp "${ROOT}/config/pricing.yaml" "${BUILD}/pricing.yaml"
(cd "${ROOT}/backend" && uv export --frozen --no-dev --no-hashes --format requirements-txt) > "${BUILD}/requirements.txt"
cat > "${BUILD}/.env" <<ENV
GOOGLE_CLOUD_PROJECT=${PROJECT_ID}
GOOGLE_CLOUD_LOCATION=${REGION}
GOOGLE_GENAI_USE_VERTEXAI=true
MUNSHI_SITE=${SITE}
ANALYST_SA_PUNE=analyst-pnq@${PROJECT_ID}.iam.gserviceaccount.com
ANALYST_SA_CHENNAI=analyst-maa@${PROJECT_ID}.iam.gserviceaccount.com
ENV
cd "$(dirname "${BUILD}")"
uv run --project "${ROOT}/backend" adk deploy agent_engine --project "${PROJECT_ID}" --region "${REGION}" \
  --display_name "Ask Munshi (${SITE})" --description "Read-only site analytics for project managers" \
  --service_account "${SA}" ask_munshi
echo "Next (needs a Gemini Enterprise licence): Gemini Enterprise -> Agents -> Add agent -> Agent Engine -> 'Ask Munshi (${SITE})'"
