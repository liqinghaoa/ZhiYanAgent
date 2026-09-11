"""Safe, shared local configuration for scripts and future application entrypoints."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DOTENV_PATH = PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    """Read local defaults without exposing credential values in public helpers."""

    model_config = SettingsConfigDict(
        env_file=DOTENV_PATH,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["dev", "release"] = Field(default="dev", validation_alias="APP_ENV")
    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")
    database_url: str = Field(default="sqlite:///data/zhiyan.db", validation_alias="DATABASE_URL")
    file_storage_root: Path = Field(default=PROJECT_ROOT / "data" / "uploads", validation_alias="FILE_STORAGE_ROOT")
    max_upload_bytes: int = Field(default=20 * 1024 * 1024, ge=1, validation_alias="MAX_UPLOAD_BYTES")

    xingchen_workflow_api_base: str | None = Field(default=None, validation_alias="XINGCHEN_WORKFLOW_API_BASE")
    xingchen_api_key: str | None = Field(default=None, validation_alias="XINGCHEN_API_KEY", repr=False)
    xingchen_api_secret: str | None = Field(default=None, validation_alias="XINGCHEN_API_SECRET", repr=False)
    ag01_flow_id: str | None = Field(default=None, validation_alias="AG01_FLOW_ID", repr=False)
    ag02_flow_id: str | None = Field(default=None, validation_alias="AG02_FLOW_ID", repr=False)
    ag03_flow_id: str | None = Field(default=None, validation_alias="AG03_FLOW_ID", repr=False)
    ag04_flow_id: str | None = Field(default=None, validation_alias="AG04_FLOW_ID", repr=False)

    xingchen_connect_timeout_seconds: int = Field(
        default=10, ge=1, validation_alias="XINGCHEN_CONNECT_TIMEOUT_SECONDS"
    )
    xingchen_read_timeout_seconds: int = Field(
        default=120, ge=1, validation_alias="XINGCHEN_READ_TIMEOUT_SECONDS"
    )
    xingchen_max_retries: int = Field(default=1, ge=0, validation_alias="XINGCHEN_MAX_RETRIES")
    ag01_execution_timeout_seconds: int = Field(default=600, ge=1, validation_alias="AG01_EXECUTION_TIMEOUT_SECONDS")
    # The published AG02 workflow has an observed complete-input duration of
    # about 144 seconds; leave enough budget for a project-context run.
    ag02_execution_timeout_seconds: int = Field(default=240, ge=1, validation_alias="AG02_EXECUTION_TIMEOUT_SECONDS")
    ag03_execution_timeout_seconds: int = Field(default=480, ge=1, validation_alias="AG03_EXECUTION_TIMEOUT_SECONDS")
    ag04_execution_timeout_seconds: int = Field(default=360, ge=1, validation_alias="AG04_EXECUTION_TIMEOUT_SECONDS")

    spark_api_base: str | None = Field(default=None, validation_alias="SPARK_API_BASE")
    spark_router_api_password: str | None = Field(
        default=None, validation_alias="SPARK_ROUTER_API_PASSWORD", repr=False
    )
    spark_router_model: str | None = Field(default=None, validation_alias="SPARK_ROUTER_MODEL")
    spark_router_temperature: float | None = Field(default=None, validation_alias="SPARK_ROUTER_TEMPERATURE")
    spark_router_timeout_seconds: int = Field(default=30, ge=1, validation_alias="SPARK_ROUTER_TIMEOUT_SECONDS")

    def ag01_missing_variable_names(self) -> tuple[str, ...]:
        """List only missing names; credential values are never returned."""
        required = (
            ("XINGCHEN_WORKFLOW_API_BASE", self.xingchen_workflow_api_base),
            ("XINGCHEN_API_KEY", self.xingchen_api_key),
            ("XINGCHEN_API_SECRET", self.xingchen_api_secret),
            ("AG01_FLOW_ID", self.ag01_flow_id),
        )
        return tuple(name for name, value in required if not value)

    def safe_summary(self) -> dict[str, str | int | bool]:
        """Return the allow-listed configuration state needed for safe diagnostics."""
        return {
            "app_env": self.app_env,
            "log_level": self.log_level,
            "database_url_configured": bool(self.database_url),
            "ag01_api_base_configured": bool(self.xingchen_workflow_api_base),
            "ag01_api_key_configured": bool(self.xingchen_api_key),
            "ag01_api_secret_configured": bool(self.xingchen_api_secret),
            "ag01_flow_id_configured": bool(self.ag01_flow_id),
            "xingchen_connect_timeout_seconds": self.xingchen_connect_timeout_seconds,
            "xingchen_read_timeout_seconds": self.xingchen_read_timeout_seconds,
        }

    def __repr__(self) -> str:
        return "Settings(<redacted>)"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load once per process; environment variables override the local .env file."""
    return Settings()
