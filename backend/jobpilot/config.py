import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+psycopg://jobpilot:jobpilot@db:5432/jobpilot"
    database_url_unpooled: str = ""
    redis_url: str = "redis://redis:6379/0"
    api_token: SecretStr = SecretStr("")
    auth_required: bool = False
    hosted_mode: bool = False
    store_resume_files_in_db: bool = False
    embedded_searches: bool = True
    automatic_search_schedule: bool = True
    search_timezone: str = "Europe/Moscow"
    data_dir: Path = Path("data")
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_chat_id: str = ""
    resend_api_key: SecretStr = SecretStr("")
    notification_email: str = ""
    notification_from: str = "JobPilot <onboarding@resend.dev>"
    notification_min_score: int = 0
    public_app_url: str = ""
    llm_provider: str = "openai"
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = ""
    development_model: Literal["huihui", "qwen3.5:4b", "qwen2.5-coder:7b"] = "qwen3.5:4b"
    assistant_model_url: str = ""
    cv_model_threads: int = Field(default=4, ge=1, le=32)
    cv_public_research: bool = True
    cv_compare_models: bool = False
    cv_scenario_model: str = Field(default="", max_length=120, pattern=r"^[\w./:-]*$")
    cv_local_embeddings: bool = False
    cv_model_name: str = Field(default="", max_length=120, pattern=r"^[\w./:-]*$")
    assistant_model_name: str = Field(
        default="gemma3:4b", min_length=1, max_length=120, pattern=r"^[\w./:-]+$"
    )
    assistant_media_url: str = ""
    llm_question_limit: int = Field(default=6, ge=0, le=50)
    browser_timeout_ms: int = 30000
    application_timeout_seconds: int = 600
    application_browser_headless: bool = False
    application_session_seconds: int = 900
    application_session_limit: int = 3
    application_idle_poll_seconds: int = Field(default=30, ge=2, le=300)


@lru_cache
def base_settings() -> Settings:
    return Settings()


workspace_id: ContextVar[str] = ContextVar("workspace_id", default="")
_scoped: ContextVar[Settings | None] = ContextVar("workspace_config", default=None)


def settings() -> Settings:
    return _scoped.get() or base_settings()


def schema_name(key: str) -> str:
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Invalid workspace identifier")
    return "jp_" + key


@contextmanager
def workspace(key: str) -> Iterator[None]:
    base = base_settings()
    cfg = (
        base.model_copy(
            update={
                "data_dir": base.data_dir / "accounts" / schema_name(key),
                "telegram_bot_token": SecretStr(""),
                "telegram_chat_id": "",
                "resend_api_key": SecretStr(""),
                "notification_email": "",
            }
        )
        if key
        else None
    )
    token = workspace_id.set(key)
    config_token = _scoped.set(cfg)
    try:
        yield
    finally:
        _scoped.reset(config_token)
        workspace_id.reset(token)
