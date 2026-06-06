"""OpenTelemetry-compatible tracing spans."""

from __future__ import annotations

import time
from typing import Any
from contextlib import contextmanager


class Span:
    """A trace span (OpenTelemetry-compatible)."""

    def __init__(
        self,
        name: str,
        attributes: dict[str, Any] | None = None,
        parent: Span | None = None,
    ) -> None:
        self.name = name
        self.attributes = attributes or {}
        self.parent = parent
        self.start_time = time.monotonic()
        self.end_time: float | None = None
        self.status = "OK"
        self.events: list[dict[str, Any]] = []

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value

    def add_event(self, name: str, attributes: dict[str, Any] | None = None) -> None:
        self.events.append({
            "name": name,
            "attributes": attributes or {},
            "timestamp": time.monotonic(),
        })

    def set_status(self, status: str) -> None:
        self.status = status

    def end(self) -> None:
        self.end_time = time.monotonic()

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


class Tracer:
    """Simple tracer that collects spans (OpenTelemetry-compatible)."""

    def __init__(self) -> None:
        self._spans: list[Span] = []
        self._current: Span | None = None

    @contextmanager
    def start_span(
        self,
        name: str,
        attributes: dict[str, Any] | None = None,
    ):
        span = Span(name, attributes, parent=self._current)
        self._spans.append(span)
        previous = self._current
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

    def get_spans(self) -> list[Span]:
        return list(self._spans)

    def get_span_dicts(self) -> list[dict[str, Any]]:
        return [s.to_dict() for s in self._spans]

    def clear(self) -> None:
        self._spans.clear()
