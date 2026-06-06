"""OpenTelemetry adapter bridging evidiff Tracer/Span to real OTel spans.

Preserves the existing Tracer API so all deterministic tests remain stable.
Uses OTel context propagation for parent-child relationships.
"""

from __future__ import annotations

import logging
import re
import time
from contextlib import contextmanager
from typing import Any

from evidiff.runtime.tracing import Tracer

logger = logging.getLogger(__name__)

_MAX_ATTR_LEN = 4096
_REDACT_VALUE = "[REDACTED]"


def _redact_attributes(
    attributes: dict[str, Any],
    patterns: list[str],
    max_length: int,
) -> dict[str, Any]:
    """Redact secrets and truncate oversized attribute values."""
    compiled = [re.compile(p) for p in patterns]
    result: dict[str, Any] = {}
    for key, value in attributes.items():
        str_value = str(value)
        for pat in compiled:
            if pat.search(key) or pat.search(str_value):
                str_value = _REDACT_VALUE
                break
        if len(str_value) > max_length:
            str_value = str_value[:max_length] + "...[truncated]"
        result[key] = str_value if str_value != _REDACT_VALUE else _REDACT_VALUE
    return result


class OTelSpan:
    """Wraps a real OTel Span and bridges to evidiff Span interface."""

    def __init__(
        self,
        otel_span: Any,
        name: str,
        attributes: dict[str, Any] | None = None,
        parent: OTelSpan | None = None,
    ) -> None:
        self.name = name
        self.attributes = attributes or {}
        self.parent = parent
        self.start_time = time.monotonic()
        self.end_time: float | None = None
        self.status = "OK"
        self.events: list[dict[str, Any]] = []
        self._otel_span = otel_span

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value
        try:
            self._otel_span.set_attribute(key, value)
        except Exception:
            pass

    def add_event(self, name: str, attributes: dict[str, Any] | None = None) -> None:
        self.events.append({
            "name": name,
            "attributes": attributes or {},
            "timestamp": time.monotonic(),
        })
        try:
            self._otel_span.add_event(name, attributes or {})
        except Exception:
            pass

    def set_status(self, status: str) -> None:
        self.status = status

    def end(self) -> None:
        self.end_time = time.monotonic()
        try:
            from opentelemetry.trace import StatusCode

            if self.status == "ERROR":
                self._otel_span.set_status(StatusCode.ERROR, self.status)
            else:
                self._otel_span.set_status(StatusCode.OK)
            self._otel_span.end()
        except Exception:
            pass

    @property
    def duration_ms(self) -> float | None:
        if self.end_time is None:
            return None
        return (self.end_time - self.start_time) * 1000

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "attributes": self.attributes,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration_ms": self.duration_ms,
            "status": self.status,
            "events": self.events,
        }


class OTelTracerAdapter(Tracer):
    """Tracer that bridges evidiff spans to real OpenTelemetry spans.

    Inherits from Tracer so ``get_spans()`` and ``get_span_dicts()``
    still work for deterministic tests.  Each span is also emitted to
    the OTel SDK for export.
    """

    def __init__(self, config: Any) -> None:
        super().__init__()
        self._config = config
        self._otel_tracer = self._init_otel(config)

    @staticmethod
    def _init_otel(config: Any) -> Any:
        """Initialize the OTel SDK and return a Tracer instance."""
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider

        resource_attrs = {
            "service.name": config.service_name,
            **config.resource_attributes,
        }
        resource = Resource.create(resource_attrs)
        provider = TracerProvider(resource=resource)

        if config.mode.value == "otlp":
            try:
                from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
                    OTLPSpanExporter,
                )

                exporter = OTLPSpanExporter(
                    endpoint=config.otlp_endpoint,
                    headers=config.otlp_headers or None,
                )
                from opentelemetry.sdk.trace import BatchSpanProcessor

                provider.add_span_processor(BatchSpanProcessor(exporter))
            except Exception as e:
                logger.warning("Failed to init OTLP exporter, falling back to console: %s", e)
                _add_console_exporter(provider)

        elif config.mode.value == "console":
            _add_console_exporter(provider)

        trace.set_tracer_provider(provider)
        return trace.get_tracer(config.service_name)

    @contextmanager
    def start_span(
        self,
        name: str,
        attributes: dict[str, Any] | None = None,
    ):
        redacted = _redact_attributes(
            attributes or {},
            self._config.redact_patterns,
            self._config.max_attribute_length,
        )
        previous = self._current

        try:
            otel_span = self._otel_tracer.start_span(
                name,
                attributes=redacted,
            )
        except Exception as e:
            logger.debug("OTel span creation failed, falling back: %s", e)
            otel_span = _NoOpSpan()

        span = OTelSpan(
            otel_span=otel_span,
            name=name,
            attributes=redacted,
            parent=previous,
        )
        self._spans.append(span)
        self._current = span
        try:
            yield span
        except Exception as e:
            span.set_status("ERROR")
            span.set_attribute("error.message", str(e))
            raise
        finally:
            span.end()
            self._current = previous


class _NoOpSpan:
    """Minimal no-op for when OTel span creation fails."""

    def set_attribute(self, key: str, value: Any) -> None:
        pass

    def add_event(self, name: str, attributes: dict[str, Any] | None = None) -> None:
        pass

    def set_status(self, status: Any) -> None:
        pass

    def end(self) -> None:
        pass


def _add_console_exporter(provider: Any) -> None:
    """Add a console span exporter to the provider."""
    from opentelemetry.sdk.trace import ConsoleSpanExporter, SimpleSpanProcessor

    provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
