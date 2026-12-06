#!/usr/bin/env bash
# Vertex AI Search for "explain why": index the contract documents and create the search engine (idempotent).
#   bash infra/search.sh
set -euo pipefail
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
gcloud services enable discoveryengine.googleapis.com
(cd "${ROOT}/backend" && DEMO_PASSWORD=x uv run python scripts/contract_docs.py ../eval/contracts)
gcloud storage cp "${ROOT}"/eval/contracts/*.html "gs://${PROJECT_ID}-media/contracts/"
gcloud projects add-iam-policy-binding "${PROJECT_ID}" --condition=None --quiet \
  --member="serviceAccount:munshi-api@${PROJECT_ID}.iam.gserviceaccount.com" --role=roles/discoveryengine.viewer >/dev/null
T="$(gcloud auth print-access-token)"
B="https://discoveryengine.googleapis.com/v1/projects/${PROJECT_ID}/locations/global/collections/default_collection"
H=(-H "Authorization: Bearer ${T}" -H "Content-Type: application/json" -H "X-Goog-User-Project: ${PROJECT_ID}")
curl -s -X POST "${B}/dataStores?dataStoreId=munshi-contracts" "${H[@]}" -d '{"displayName":"Munshi contracts and site rules","industryVertical":"GENERIC","solutionTypes":["SOLUTION_TYPE_SEARCH"],"contentConfig":"CONTENT_REQUIRED"}' >/dev/null || true
sleep 5
curl -s -X POST "${B}/dataStores/munshi-contracts/branches/default_branch/documents:import" "${H[@]}" \
  -d "{\"gcsSource\":{\"inputUris\":[\"gs://${PROJECT_ID}-media/contracts/*.html\"],\"dataSchema\":\"content\"},\"reconciliationMode\":\"FULL\"}"
curl -s -X POST "${B}/engines?engineId=munshi-contracts-search" "${H[@]}" -d '{"displayName":"Munshi explain-why","dataStoreIds":["munshi-contracts"],"solutionType":"SOLUTION_TYPE_SEARCH","industryVertical":"GENERIC","searchEngineConfig":{"searchTier":"SEARCH_TIER_ENTERPRISE","searchAddOns":["SEARCH_ADD_ON_LLM"]}}' >/dev/null || true
echo "Engine: projects/${PROJECT_ID}/locations/global/collections/default_collection/engines/munshi-contracts-search"
