import os

# Test-only credentials (never the real ones, which live in Secret Manager / backend/.env)
os.environ["DEMO_PASSWORD"] = "test-demo-pw"
os.environ["PM_SIGNUP_CODE"] = "test-pm-code"

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()
