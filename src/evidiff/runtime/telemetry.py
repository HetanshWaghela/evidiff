"""Production-grade OpenTelemetry integration for Evidiff.

Provides typed config for tracing modes and a factory that returns
the appropriate Tracer instance.  The existing Tracer/Span API is
preserved so all deterministic tests remain stable.

Modes:
    disabled  – no spans collected (Tracer still usable, just no-op)
    memory    – in-memory span collection (default, used by tests)
    console   – prints spans to stdout via OTel SDK
    otlp      – exports to an OTLP collector (e.g. Jaeger, Collector)
"""

from __future__ import annotations

import logging
import os
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class TelemetryMode(str, Enum):
    """Supported telemetry export modes."""

    DISABLED = "disabled"
    MEMORY = "memory"
    CONSOLE = "console"
    OTLP = "otlp"


class TelemetryConfig(BaseModel):
    """Typed configuration for Evidiff telemetry.

    Reads sensible defaults from environment variables:
        EVIDIFF_TELEMETRY_MODE  – one of disabled|memory|console|otlp
        OTEL_EXPORTER_OTLP_ENDPOINT – collector endpoint (for otlp mode)
        OTEL_SERVICE_NAME – service name reported to collector
    """

    mode: TelemetryMode = Field(
        default_factory=lambda: TelemetryMode(
            os.environ.get("EVIDIFF_TELEMETRY_MODE", "memory")
        )
    )
    service_name: str = Field(
        default_factory=lambda: os.environ.get("OTEL_SERVICE_NAME", "evidiff")
    )
    otlp_endpoint: str = Field(
        default_factory=lambda: os.environ.get(
            "OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317"
        )
    )
    otlp_protocol: str = Field(
        default_factory=lambda: os.environ.get("OTEL_EXPORTER_OTLP_PROTOCOL", "grpc")
    )
    otlp_headers: dict[str, str] = Field(default_factory=dict)
    resource_attributes: dict[str, str] = Field(default_factory=dict)
    max_attribute_length: int = 4096
    redact_patterns: list[str] = Field(
        default_factory=lambda: [
            r"(?i)(api[_-]?key|authorization|bearer|secret|password|token)",
        ]
    )

    @classmethod
    def from_env(cls) -> TelemetryConfig:
        """Load config from environment with sensible defaults."""
        headers_raw = os.environ.get("OTEL_EXPORTER_OTLP_HEADERS", "")
        headers: dict[str, str] = {}
        if headers_raw:
            for pair in headers_raw.split(","):
                if "=" in pair:
                    k, v = pair.split("=", 1)
                    headers[k.strip()] = v.strip()
        return cls(otlp_headers=headers)


def build_telemetry(config: TelemetryConfig | None = None) -> Any:
    """Build a Tracer from telemetry config.

    Returns the existing evidiff Tracer backed by the chosen export mode.
    When ``opentelemetry`` packages are not installed and mode requires them,
    falls back to ``memory`` mode with a warning.
    """
    from evidiff.runtime.tracing import Tracer

    if config is None:
        config = TelemetryConfig.from_env()

    if config.mode == TelemetryMode.DISABLED:
        return Tracer()

    try:
        import opentelemetry  # noqa: F401
    except ImportError:
        if config.mode in (TelemetryMode.OTLP, TelemetryMode.CONSOLE):
            logger.warning(
                "opentelemetry packages not installed; falling back to memory mode. "
                "Install with: pip install evidiff[otel]"
            )
            config.mode = TelemetryMode.MEMORY
        else:
            return Tracer()

    return _build_otel_tracer(config)


def _build_otel_tracer(config: TelemetryConfig) -> Any:
    """Build the real OTel-backed Tracer adapter."""
    from evidiff.runtime.otel import OTelTracerAdapter

    return OTelTracerAdapter(config)
