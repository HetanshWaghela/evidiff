"""Evidiff configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class GroqConfig:
    api_key: str = ""
    base_url: str = "https://api.groq.com/openai/v1"
    model_tool: str = "openai/gpt-oss-120b"
    model_structured: str = "openai/gpt-oss-120b"


@dataclass
class EvidiffConfig:
    groq: GroqConfig = field(default_factory=GroqConfig)
    allow_network: bool = False
    artifact_root: Path = field(default_factory=lambda: Path("artifacts"))
    repo_root: Path = field(default_factory=lambda: Path.cwd())


def load_config() -> EvidiffConfig:
    return EvidiffConfig(
        groq=GroqConfig(
            api_key=os.environ.get("GROQ_API_KEY", ""),
            base_url=os.environ.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
            model_tool=os.environ.get("GROQ_MODEL_TOOL", "openai/gpt-oss-120b"),
            model_structured=os.environ.get("GROQ_MODEL_STRUCTURED", "openai/gpt-oss-120b"),
        ),
        allow_network=os.environ.get("EVIDIFF_ALLOW_NETWORK", "0") == "1",
    )
