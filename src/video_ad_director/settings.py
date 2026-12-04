"""Application settings loaded from environment variables and optional .env files."""

import json
from functools import lru_cache
from typing import Annotated, Any

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from video_ad_director.llm import DEFAULT_TEXT_MODEL
from video_ad_director.models import DEFAULT_MAX_VIDEO_BUDGET_USD
from video_ad_director.video_client import DEFAULT_FAL_VIDEO_MODEL
from video_ad_director.video_judge import DEFAULT_JUDGE_MODEL

DEFAULT_ALLOWED_ORIGINS: tuple[str, ...] = (
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "https://fgm9000.github.io",
)


class Settings(BaseSettings):
    """Runtime configuration for API keys, model IDs, CORS, and quota limits."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openrouter_api_key: str = ""
    fal_key: str = ""
    pexels_api_key: str = ""
    live_render_token: str = ""
    job_token_secret: str = ""
    llm_text_model: str = DEFAULT_TEXT_MODEL
    llm_judge_model: str = DEFAULT_JUDGE_MODEL
    fal_video_model: str = DEFAULT_FAL_VIDEO_MODEL
    default_max_video_budget_usd: float = DEFAULT_MAX_VIDEO_BUDGET_USD
    allowed_origins: Annotated[list[str], NoDecode] = list(DEFAULT_ALLOWED_ORIGINS)
    rate_limit_per_minute: int = 10
    daily_text_cap: int = 200
    daily_render_cap: int = 10
    fake_model: bool = False

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_allowed_origins(cls, value: Any) -> list[str]:
        """Parse ALLOWED_ORIGINS from a list, JSON array string, or comma-separated string."""
        if isinstance(value, list):
            return [cleaned for item in value if (cleaned := str(item).strip())]
        if not isinstance(value, str):
            return []
        stripped = value.strip()
        if not stripped:
            return []
        if stripped.startswith("["):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                return []
            if isinstance(parsed, list):
                return [cleaned for item in parsed if (cleaned := str(item).strip())]
            return []
        return [cleaned for part in stripped.split(",") if (cleaned := part.strip())]


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance loaded from the environment."""
    return Settings()
