from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import AliasChoices, Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    ai_credentials_key: str = Field(default="", repr=False)
    chat_provider: str = "nvidia"
    groq_api_key: str = Field(default="", repr=False)
    groq_model: str = "openai/gpt-oss-120b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    nvidia_api_key: str = Field(default="", repr=False)
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    chat_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    embedding_model: str = "nvidia/nemotron-3-embed-1b"
    ai_enabled: bool = True
    ai_timeout_seconds: int = 22
    ai_max_tokens: int = 1800
    ai_max_concurrent: int = Field(default=4, ge=1, le=16)
    ai_retry_attempts: int = Field(default=3, ge=1, le=4)
    ai_cache_seconds: int = Field(default=86400, ge=0, le=604800)
    ai_circuit_failures: int = Field(default=3, ge=1, le=20)
    ai_circuit_seconds: int = Field(default=30, ge=1, le=300)
    retrieval_context_chars: int = 24000
    app_name: str = "Repository Intelligence"
    database_url: str = "sqlite:///./repo_intelligence.db"
    cors_origins: str = "http://localhost:3000"
    ingestion_mode: str = "inline"
    worker_poll_seconds: float = 2.0
    ingestion_stale_seconds: int = Field(default=1800, ge=300)
    github_client_id: str = ""
    github_client_secret: str = Field(default="", repr=False)
    github_install_url: str = ""
    github_credentials_key: str = Field(default="", repr=False)
    backend_api_key: str = ""
    email_verification_enabled: bool = False
    resend_api_key: str = Field(default="", validation_alias=AliasChoices("RESEND_API_KEY", "resend_api_token"))
    resend_from_email: str = "Repo Intelligence <noreply@shiptek.space>"
    public_app_url: str = "https://repo-intelligence.shiptek.space"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
