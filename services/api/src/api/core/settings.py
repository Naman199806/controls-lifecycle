"""Process settings: loaded once, fail fast with a clear message."""
from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class SettingsError(RuntimeError):
    """Raised at startup when configuration is invalid."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_ENV: Literal["dev", "test", "staging", "prod"] = "prod"
    INGEST_API_KEY: str | None = None
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    MAX_UPLOAD_MB: int = Field(25, ge=1, le=1024)
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(default_factory=list)
    RATE_LIMIT_PER_MIN: int = Field(120, ge=0)  # 0 disables limiting
    DATABASE_URL: str | None = None
    REDIS_URL: str | None = None
    # auth (see docs/auth.md)
    SUPABASE_JWT_SECRET: str | None = None
    SUPABASE_JWKS_URL: str | None = None
    SUPABASE_JWT_AUD: str | None = "authenticated"
    SUPABASE_JWT_ISS: str | None = None
    DEFAULT_TENANT_ID: str = "default"
    API_KEYS_JSON: str | None = None

    @field_validator("LOG_LEVEL", mode="before")
    @classmethod
    def _upper(cls, v):
        return v.upper() if isinstance(v, str) else v

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _split(cls, v):
        if isinstance(v, str):
            if v.strip().startswith("["):
                import json
                return json.loads(v)
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @field_validator("INGEST_API_KEY", "DATABASE_URL", "REDIS_URL", "SUPABASE_JWT_SECRET",
                     "SUPABASE_JWKS_URL", "SUPABASE_JWT_ISS", "API_KEYS_JSON", mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v


def load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()
        )
        raise SettingsError(f"Invalid configuration: {problems}") from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
