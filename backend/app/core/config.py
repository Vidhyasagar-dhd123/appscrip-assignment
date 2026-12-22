from functools import lru_cache
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    app_name: str = "FrostWatch"
    app_env: str = "development"
    log_level: str = "INFO"

    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    database_url: str = "postgresql+asyncpg://frostwatch:frostwatch_dev_password@postgres:5432/frostwatch"
    redis_url: str = "redis://redis:6379/0"
    redis_stream_key: str = "frostwatch:events"
    redis_consumer_group: str = "frostwatch-event-workers"
    redis_dlq_stream_key: str = "frostwatch:events:dlq"
    redis_pubsub_channel: str = "frostwatch:live_updates"
    redis_idempotency_ttl_seconds: int = 86400
    worker_reclaim_idle_ms: int = 30000
    worker_max_retries: int = 3
    notification_stub_fail: bool = False
    event_batch_max_size: int = 500
    run_embedded_workers: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Convert standard postgres:// or postgresql:// URLs to asyncpg format for cloud providers."""
        if not isinstance(value, str):
            return value
        url = value.strip()
        if url.startswith("postgres://"):
            url = "postgresql+asyncpg://" + url[len("postgres://") :]
        elif url.startswith("postgresql://"):
            url = "postgresql+asyncpg://" + url[len("postgresql://") :]
        if "sslmode=" in url:
            url = url.replace("sslmode=", "ssl=")
        return url

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
