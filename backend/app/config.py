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
    live_fallback_model: str = "gemini-live-2.5-flash-native-audio"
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
    photo_store: str = "local"  # local | gcs
    local_media_dir: str = "media"

    undo_window_seconds: int = 120
    draft_stale_seconds: int = 300
    shortage_auto_accept_inr: Decimal = Decimal(2000)
    require_voice_transcript: bool = True
    demo_pin: str = "1027"
    default_site_code: str = "PNQ-B"


@lru_cache
def get_settings() -> Settings:
    return Settings()
