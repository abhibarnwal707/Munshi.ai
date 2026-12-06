"""Print the Looker Studio link for the AI Munshi dashboard (see app/services/looker.py).
    uv run python scripts/looker_link.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings  # noqa: E402
from app.services.looker import link  # noqa: E402

if __name__ == "__main__":
    s = get_settings()
    print(link(s.google_cloud_project, s.bq_dataset))
