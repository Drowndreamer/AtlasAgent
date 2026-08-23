"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc


@dataclass(slots=True)
class Settings:
    app_name: str = "Atlas Agent"
    environment: str = "development"
    database_path: Path = Path("data/atlas.db")
    checkpoint_path: Path = Path("data/checkpoints.db")
    project_root: Path = Path(".")
    default_provider: str = "mock"
    default_model: str = "atlas-rule-based"
    fallback_provider: str = "mock"
    fallback_model: str = "atlas-rule-based"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: str = ""
    request_timeout: float = 30.0
    max_retries: int = 2
    temperature: float = 0.0
    context_token_limit: int = 8192
    max_iterations: int = 12
    max_runtime_seconds: int = 120
    max_tool_calls: int = 30
    max_same_action: int = 3
    max_tool_result_chars: int = 6000
    max_concurrent_tools: int = 4
    allowed_url_domains: tuple[str, ...] = ()

    @classmethod
    def from_env(cls, *, root: Path | None = None) -> Settings:
        load_dotenv()
        project_root = Path(_env("ATLAS_PROJECT_ROOT", str(root or Path.cwd()))).resolve()
        database_path = Path(_env("ATLAS_DATABASE_PATH", "data/atlas.db"))
        checkpoint_path = Path(_env("ATLAS_CHECKPOINT_PATH", "data/checkpoints.db"))
        if not database_path.is_absolute():
            database_path = project_root / database_path
        if not checkpoint_path.is_absolute():
            checkpoint_path = project_root / checkpoint_path
        domains = tuple(
            item.strip().lower()
            for item in _env("ATLAS_ALLOWED_URL_DOMAINS", "").split(",")
            if item.strip()
        )
        settings = cls(
            app_name=_env("ATLAS_APP_NAME", "Atlas Agent"),
            environment=_env("ATLAS_ENVIRONMENT", "development"),
            database_path=database_path,
            checkpoint_path=checkpoint_path,
            project_root=project_root,
            default_provider=_env("ATLAS_DEFAULT_PROVIDER", "mock"),
            default_model=_env("ATLAS_DEFAULT_MODEL", "atlas-rule-based"),
            fallback_provider=_env("ATLAS_FALLBACK_PROVIDER", "mock"),
            fallback_model=_env("ATLAS_FALLBACK_MODEL", "atlas-rule-based"),
            openai_base_url=_env("ATLAS_OPENAI_BASE_URL", "https://api.openai.com/v1"),
            openai_api_key=_env("ATLAS_OPENAI_API_KEY", ""),
            request_timeout=_float_env("ATLAS_REQUEST_TIMEOUT", 30.0),
            max_retries=_int_env("ATLAS_MAX_RETRIES", 2),
            temperature=_float_env("ATLAS_TEMPERATURE", 0.0),
            context_token_limit=_int_env("ATLAS_CONTEXT_TOKEN_LIMIT", 8192),
            max_iterations=_int_env("ATLAS_MAX_ITERATIONS", 12),
            max_runtime_seconds=_int_env("ATLAS_MAX_RUNTIME_SECONDS", 120),
            max_tool_calls=_int_env("ATLAS_MAX_TOOL_CALLS", 30),
            max_same_action=_int_env("ATLAS_MAX_SAME_ACTION", 3),
            max_tool_result_chars=_int_env("ATLAS_MAX_TOOL_RESULT_CHARS", 6000),
            max_concurrent_tools=_int_env("ATLAS_MAX_CONCURRENT_TOOLS", 4),
            allowed_url_domains=domains,
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        providers = {self.default_provider, self.fallback_provider}
        unknown = providers - {"mock", "openai-compatible"}
        if unknown:
            raise ValueError(f"Unsupported provider(s): {', '.join(sorted(unknown))}")
        if self.context_token_limit < 256:
            raise ValueError("ATLAS_CONTEXT_TOKEN_LIMIT must be at least 256")
        if self.max_iterations < 1 or self.max_runtime_seconds < 1:
            raise ValueError("Agent limits must be positive")
        if self.max_tool_calls < 1 or self.max_same_action < 1:
            raise ValueError("Tool limits must be positive")
        if "openai-compatible" in providers and not self.openai_api_key:
            raise ValueError(
                "ATLAS_OPENAI_API_KEY is required when a configured provider is openai-compatible"
            )

    def ensure_directories(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
