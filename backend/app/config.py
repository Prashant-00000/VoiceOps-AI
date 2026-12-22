"""Centralised, validated configuration for VoiceOps AI."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve repository root relative to backend/app/config.py
REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional .env."""

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "VoiceOps AI"
    app_env: str = Field(default="development")
    log_level: str = Field(default="INFO")
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")
    api_access_key: str = Field(default="")

    # Groq API & Models (verified against Groq official docs)
    groq_api_key: str = Field(default="")
    llm_model: str = Field(default="openai/gpt-oss-20b")
    borrower_model: str = Field(default="openai/gpt-oss-20b")
    evaluator_model: str = Field(default="openai/gpt-oss-120b")
    stt_model: str = Field(default="whisper-large-v3-turbo")
    tts_provider: str = Field(default="gtts")

    # Persistence & Queue
    database_url: str = Field(
        default="postgresql+psycopg://voiceops:voiceops@localhost:5432/voiceops"
    )
    redis_url: str = Field(default="redis://localhost:6379/0")

    # Simulation & Execution
    seed: int = Field(default=42)
    mock_llm: bool = Field(default=True)
    max_conversation_turns: int = Field(default=12, ge=2, le=40)
    max_concurrent_calls: int = Field(default=3, ge=1, le=20)
    max_api_retries: int = Field(default=3, ge=0, le=10)
    llm_timeout_seconds: int = Field(default=30, ge=5, le=180)

    # Call Scheduling Window (RBI recovery-agent guidelines: 08:00–19:00 IST)
    call_timezone: str = Field(default="Asia/Kolkata")
    call_start_hour: int = Field(default=8, ge=0, le=23)
    call_end_hour: int = Field(default=19, ge=1, le=24)

    # Optional Guardian Integration
    guardian_project_path: str = Field(default="")

    # Voice Upload Settings
    max_audio_upload_mb: int = Field(default=10, ge=1, le=100)
    retain_synthetic_audio: bool = Field(default=False)

    @model_validator(mode="after")
    def validate_runtime_rules(self) -> Settings:
        if self.call_start_hour >= self.call_end_hour:
            raise ValueError(
                f"CALL_START_HOUR ({self.call_start_hour}) must be less than "
                f"CALL_END_HOUR ({self.call_end_hour})."
            )
        if not self.mock_llm and not self.groq_api_key.strip():
            raise ValueError(
                "GROQ_API_KEY is required when MOCK_LLM=false. "
                "Set MOCK_LLM=true to run without external API credentials."
            )
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
