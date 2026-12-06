"""Ask Munshi for Vertex AI Agent Engine (and, from there, Gemini Enterprise): the same governed, read-only
BigQuery analyst agent that runs on /pm. One deployment per site, so row-level security keeps it to that site.
Built by infra/agent_engine.sh, which copies backend/app next to this file."""

import os

from app.agent.analyst import build_analyst

root_agent = build_analyst(os.environ.get("MUNSHI_SITE", "PNQ-B"), {})
