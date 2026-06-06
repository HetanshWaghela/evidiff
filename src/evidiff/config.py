"""Centralized configuration for Evidiff.

Configuration precedence (highest to lowest):
1. Explicit function/CLI values
2. Process environment variables
3. .env file values
4. Typed defaults

The .env file is loaded from the repository root if present.
GROQ_API_KEY is never printed, serialized, or included in error messages.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings


class GroqConfig(BaseSettings):
    """Groq LLM provider configuration.

    Reads from environment variables and .env file.
    Precedence: explicit kwargs > env > .env > defaults.
    """

    api_key: str = Field(default="", repr=False)
    base_url: str = "https://api.groq.com/openai/v1"
    model_tool: str = "openai/gpt-oss-120b"
    model_structured: str = "openai/gpt-oss-120b"

    # Deliberately do not auto-load `.env` here. Plain GroqConfig() is used by
    # deterministic tests and libraries that must only observe process env.
    # Repository-local dotenv discovery belongs to the explicit load_config()
    # boundary below.
    model_config = {"env_prefix": "GROQ_", "env_file_encoding": "utf-8", "extra": "ignore"}

    @field_validator("base_url")
    @classmethod
    def _validate_base_url(cls, v: str) -> str:
        if v and not v.startswith(("http://", "https://")):
            raise ValueError(f"GROQ_BASE_URL must start with http:// or https://, got: {v!r}")
        return v

    def has_credentials(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    def __repr__(self) -> str:
        return (
            f"GroqConfig(api_key=REDACTED, base_url={self.base_url!r}, "
            f"model_tool={self.model_tool!r}, model_structured={self.model_structured!r})"
        )


class OpenCodeConfig(BaseSettings):
    """opencode Zen gateway configuration (OpenAI-compatible).

    Reads from OPENCODE_* environment variables and .env.
    """

    api_key: str = Field(default="", repr=False)
    base_url: str = "https://opencode.ai/zen/v1"
    model: str = "deepseek-v4-flash"

    model_config = {"env_prefix": "OPENCODE_", "env_file_encoding": "utf-8", "extra": "ignore"}

    @field_validator("base_url")
    @classmethod
    def _validate_base_url(cls, v: str) -> str:
        if v and not v.startswith(("http://", "https://")):
            raise ValueError(f"OPENCODE_BASE_URL must start with http:// or https://, got: {v!r}")
        return v

    def has_credentials(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    def __repr__(self) -> str:
        return (
            f"OpenCodeConfig(api_key=REDACTED, base_url={self.base_url!r}, "
            f"model={self.model!r})"
        )


class EvidiffConfig:
    """Top-level Evidiff configuration.

    Composes GroqConfig + OpenCodeConfig with runtime settings.
    Provides explicit configuration precedence control.
    """

    def __init__(
        self,
        *,
        groq: GroqConfig | None = None,
        opencode: OpenCodeConfig | None = None,
        allow_network: bool = False,
        artifact_root: Path | str = "artifacts",
        repo_root: Path | str | None = None,
        telemetry: Any | None = None,
    ) -> None:
        self.groq = groq or GroqConfig()
        self.opencode = opencode or OpenCodeConfig()
        self.allow_network = allow_network
        self.artifact_root = Path(artifact_root)
        self.repo_root = Path(repo_root) if repo_root else Path.cwd()
        self.telemetry = telemetry

    @classmethod
    def from_env(
        cls,
        *,
        dotenv_path: Path | str | None = None,
        allow_network: bool | None = None,
        artifact_root: str | None = None,
        repo_root: str | None = None,
        telemetry: Any | None = None,
    ) -> EvidiffConfig:
        """Load config from environment, optionally loading a .env file.

        Precedence:
        - Explicit kwargs override env and .env
        - Process environment overrides .env
        - .env file overrides defaults
        """
        env_file: str | None = None
        if dotenv_path is not None:
            env_file = str(Path(dotenv_path))
        else:
            repo = Path.cwd()
            candidate = repo / ".env"
            if candidate.is_file():
                env_file = str(candidate)

        kwargs: dict[str, Any] = {}
        if allow_network is not None:
            kwargs["allow_network"] = allow_network
        if artifact_root is not None:
            kwargs["artifact_root"] = artifact_root
        if repo_root is not None:
            kwargs["repo_root"] = repo_root
        if telemetry is not None:
            kwargs["telemetry"] = telemetry

        provider_kwargs: dict[str, Any] = {}
        if env_file is not None:
            provider_kwargs["_env_file"] = env_file

        return cls(
            groq=GroqConfig(**provider_kwargs) if provider_kwargs else GroqConfig(),
            opencode=OpenCodeConfig(**provider_kwargs) if provider_kwargs else OpenCodeConfig(),
            **kwargs,
        )

    def build_groq_client(self, **overrides: Any) -> Any:
        """Build a GroqModelClient from this config.

        Explicit overrides take precedence over config values.
        Raises MissingCredentials if api_key is missing and not overridden.
        """
        from evidiff.runtime.errors import MissingCredentials
        from evidiff.runtime.model_client import GroqModelClient

        api_key = overrides.pop("api_key", self.groq.api_key)
        base_url = overrides.pop("base_url", self.groq.base_url)
        model_tool = overrides.pop("model_tool", self.groq.model_tool)
        model_structured = overrides.pop("model_structured", self.groq.model_structured)

        if not api_key or not api_key.strip():
            raise MissingCredentials(
                "GROQ_API_KEY is required for live Groq calls. "
                "Set it in .env, environment, or pass explicitly."
            )

        return GroqModelClient(
            api_key=api_key,
            base_url=base_url,
            model_tool=model_tool,
            model_structured=model_structured,
            **overrides,
        )

    def build_opencode_client(self, **overrides: Any) -> Any:
        """Build an OpenCodeModelClient (opencode Zen, OpenAI-compatible).

        Explicit overrides take precedence over config values.
        Raises MissingCredentials if the opencode API key is missing.
        """
        from evidiff.runtime.errors import MissingCredentials
        from evidiff.runtime.model_client import OpenCodeModelClient

        api_key = overrides.pop("api_key", self.opencode.api_key)
        base_url = overrides.pop("base_url", self.opencode.base_url)
        model = overrides.pop("model", self.opencode.model)

        if not api_key or not api_key.strip():
            raise MissingCredentials(
                "OPENCODE_API_KEY is required for live opencode calls. "
                "Set it in .env, environment, or pass explicitly."
            )

        return OpenCodeModelClient(
            api_key=api_key,
            base_url=base_url,
            model_tool=model,
            model_structured=model,
            **overrides,
        )

    def __repr__(self) -> str:
        return (
            f"EvidiffConfig(groq={self.groq!r}, opencode={self.opencode!r}, "
            f"allow_network={self.allow_network}, "
            f"artifact_root={self.artifact_root!r}, repo_root={self.repo_root!r})"
        )


def load_config(
    *,
    dotenv_path: Path | str | None = None,
    allow_network: bool | None = None,
    artifact_root: str | None = None,
    repo_root: str | None = None,
) -> EvidiffConfig:
    """Convenience factory for loading EvidiffConfig from environment."""
    return EvidiffConfig.from_env(
        dotenv_path=dotenv_path,
        allow_network=allow_network,
        artifact_root=artifact_root,
        repo_root=repo_root,
    )
