from __future__ import annotations

from decimal import Decimal
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    google_cloud_project: str = "munshi-ai-516211"
    google_cloud_location: str = "us-central1"
    google_genai_use_vertexai: bool = True

    live_model: str = "gemini-3.8-live"
    live_fallback_model: str = ""  # optional; the 2.5 native-audio model retires on Vertex on 2026-12-13
    vision_model: str = "gemini-3.8-flash"
    text_model: str = "gemini-3.8-flash"
    vision_location: str = "global"
    live_voice_name: str = "Kore"

    vad_start_sensitivity: str = "START_SENSITIVITY_HIGH"  # eval: LOW clipped onsets in noise
    vad_end_sensitivity: str = "END_SENSITIVITY_LOW"
    vad_prefix_padding_ms: int = 400  # keep the first word when speech starts in noise
    vad_silence_duration_ms: int = 1000  # wait 1 s of silence so sentences finish

    database_url: str = "postgresql+asyncpg://munshi:munshi@localhost:5432/munshi"
    gcs_bucket: str = "munshi-ai-516211-media"
    pubsub_topic: str = "munshi-exceptions"
    bq_dataset: str = "munshi"
    firestore_enabled: bool = False
    pubsub_enabled: bool = False
    bigquery_enabled: bool = False
    events_topic: str = "munshi-events"  # Pub/Sub -> BigQuery subscription target munshi_raw.events
    dlp_enabled: bool = False  # Sensitive Data Protection tokenization before export (local HMAC fallback when off)
    dlp_token_key_b64: str = ""  # dev only; prod reads Secret Manager munshi-dlp-key
    analyst_enabled: bool = True
    analyst_model: str = "gemini-3.8-flash"
    analyst_location: str = "global"
    analyst_max_bytes_billed: int = 200_000_000  # per SQL query
    analyst_requests_per_day: int = 40  # per account
    analyst_sa_pune: str = ""  # analyst-pnq@<project>.iam.gserviceaccount.com (impersonated, row-level filtered)
    analyst_sa_chennai: str = ""
    tracing_enabled: bool = False
    analytics_admins: str = ""  # extra principals with all-site access, e.g. "user:you@example.com" (env only)
    photo_store: str = "local"  # local | gcs
    local_media_dir: str = "media"

    undo_window_seconds: int = 120
    draft_stale_seconds: int = 300
    shortage_auto_accept_inr: Decimal = Decimal(2000)
    require_voice_transcript: bool = True
    # Demo mode allows reset/reseed and self-signup. Off by default; DEMO_PIN must come from Secret Manager.
    demo_mode: bool = False
    demo_pin: str = ""

    # --- accounts ---
    auth_secret: str = "dev-only-change-me"  # set AUTH_SECRET on Cloud Run
    auth_token_ttl_hours: int = 72
    pm_signup_code: str = ""  # Secret Manager munshi-pm-code; empty = PM signup disabled
    demo_password: str = ""  # Secret Manager munshi-demo-password; empty = random (demo logins unusable)
    signups_per_ip_per_hour: int = 5

    # --- AI usage limits (per user unless noted) ---
    quota_enabled: bool = True
    quota_supervisor_minutes_per_day: int = 20
    # Owner/recording accounts that need more voice minutes on demo day (comma-separated emails). Keep the PUBLIC
    # judge accounts out of it: their limits protect the credits. The project-wide token ceiling still applies.
    quota_boost_emails: str = ""
    quota_boost_minutes_per_day: int = 90
    quota_pm_minutes_per_day: int = 10
    quota_tokens_per_day: int = 300_000
    quota_sessions_per_day: int = 40
    quota_photos_per_day: int = 40
    quota_global_tokens_per_day: int = 5_000_000  # whole project
    session_max_minutes: int = 10
    idle_timeout_seconds: int = 150  # no user speech -> close the live session (room for narration and the PM step)
    vapid_public_key: str = ""  # Web Push (base64url, uncompressed P-256); Secret Manager munshi-vapid-*
    vapid_private_key: str = ""
    vapid_subject: str = "https://munshi.example"  # contact URL sent to push services (no personal email)
    escalate_remind_minutes: int = 15  # no PM decision -> re-notify
    escalate_backup_minutes: int = 45  # still none -> backup approver + tell the supervisor
    vertex_search_engine: str = ""  # projects/<p>/locations/global/collections/default_collection/engines/<id>
    pilot_code: str = ""  # Secret Manager munshi-pilot-code: unlocks /record for the real-voice pilot (empty = off)
    cron_secret: str = ""  # Secret Manager munshi-cron-secret; Cloud Scheduler sends it (empty = cron endpoint off)
    # read-back finished PLAYING, no transcribed speech for this long -> ask "haan ya nahi?" (0 = off). 7 s covers
    # reaction (~1 s) + "haan" (~1 s) + VAD end-of-speech (1 s) + transcription; 4 s raced the normal answer.
    confirm_reask_seconds: float = 7.0
    confirm_reask_max: int = 2  # re-asks per read-back
    off_topic_limit: int = 3  # consecutive off-topic turns -> end session
    default_site_code: str = "PNQ-B"


INSECURE_PINS = {"", "1027", "0000", "1234"}
DEV_AUTH_SECRET = "dev-only-change-me"


def check_startup(s: Settings, env: dict[str, str]) -> None:
    """Refuse to start with settings that are unsafe on a public URL."""
    if s.demo_mode and s.demo_pin in INSECURE_PINS:
        raise RuntimeError("DEMO_MODE=true needs a non-default DEMO_PIN (set it from Secret Manager)")
    if env.get("K_SERVICE") and s.auth_secret == DEV_AUTH_SECRET:
        raise RuntimeError("AUTH_SECRET is the dev default on Cloud Run; set it from Secret Manager")


@lru_cache
def get_settings() -> Settings:
    return Settings()
