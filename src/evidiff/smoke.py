"""Bounded, opt-in live Groq smoke path.

Proves the actual Groq adapter, model-driven tool selection, and separate
structured extraction path without making the deterministic demo dependent
on live network access.

Requires:
  - EVIDIFF_LIVE_GROQ=1 environment variable
  - GROQ_API_KEY set in environment or .env
  - Network permission (allow_network=True or --allow-network)

Never displays request authorization headers or the API key.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

from evidiff.runtime.errors import (
    MissingCredentials,
    ModelOutputError,
    RateLimitExceededError,
)
from evidiff.runtime.events import (
    EventType,
    ModelCallEvent,
    ModelResponseEvent,
    _new_event_id,
)
from evidiff.runtime.model_client import GroqModelClient
from evidiff.runtime.registry import ToolRegistry
from evidiff.runtime.tracing import Tracer


# --- Budget ---


@dataclass
class SmokeBudget:
    """Strict bounds for the live smoke path."""

    max_requests: int = 4
    max_tokens_estimate: int = 2000
    timeout_seconds: float = 30.0
    requests_per_second: float = 2.0
    max_retries: int = 1


# --- Result ---


@dataclass
class SmokeResult:
    """Typed result from a smoke run."""

    ok: bool
    steps: list[SmokeStep] = field(default_factory=list)
    tool_name_mapping: dict[str, str] = field(default_factory=dict)
    error: str | None = None
    request_count: int = 0
    total_duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "steps": [s.__dict__ for s in self.steps],
            "tool_name_mapping": self.tool_name_mapping,
            "error": self.error,
            "request_count": self.request_count,
            "total_duration_ms": self.total_duration_ms,
        }


@dataclass
class SmokeStep:
    """Single step within a smoke run."""

    name: str
    ok: bool
    detail: str = ""
    provider_tool_name: str | None = None
    registry_tool_name: str | None = None


# --- Guard ---


def require_live_groq_env() -> None:
    """Fail fast if live Groq environment is not configured.

    Raises MissingCredentials with an actionable message.
    """
    flag = os.environ.get("EVIDIFF_LIVE_GROQ", "")
    if flag != "1":
        raise MissingCredentials(
            "EVIDIFF_LIVE_GROQ=1 is required to run live Groq smoke. "
            "Set EVIDIFF_LIVE_GROQ=1 in your environment."
        )
    from evidiff.config import load_config

    if not load_config().groq.has_credentials():
        raise MissingCredentials(
            "GROQ_API_KEY is required for live Groq calls. "
            "Set it in .env, environment, or pass explicitly."
        )


# --- Registry for smoke ---


def _build_smoke_registry() -> ToolRegistry:
    """Build a bounded registry from real, safe Evidiff catalog specs."""
    from evidiff.tools.catalog import build_tool_catalog

    safe_names = {
        "dependency.compare_versions",
        "research.dedupe_sources",
        "migration.classify_breaking_changes",
    }
    registry = ToolRegistry()
    for spec in build_tool_catalog():
        if spec.name in safe_names:
            registry.register(spec)
    return registry


# --- Smoke runner ---


async def run_groq_smoke(
    *,
    client: GroqModelClient | None = None,
    budget: SmokeBudget | None = None,
    allow_network: bool = False,
) -> SmokeResult:
    """Run a bounded live Groq smoke path.

    Exercises:
    1. One model-driven local tool-selection request using the real registry.
    2. One separate structured-output extraction request.
    3. Provider-safe tool name mapping validation.

    Args:
        client: Optional pre-built client. If None, builds from config.
        budget: Optional custom budget. Uses strict defaults.
        allow_network: Must be True to proceed.

    Returns:
        SmokeResult with step details, name mapping, and metrics.
    """
    if not allow_network:
        raise MissingCredentials(
            "Network permission required for live Groq smoke. "
            "Pass --allow-network or set allow_network=True."
        )

    budget = budget or SmokeBudget()
    result = SmokeResult(ok=False)
    tracer = Tracer()
    events: list[Any] = []
    run_id = f"smoke_{_new_event_id()}"

    start_time = time.monotonic()
    request_count = 0

    if client is None:
        require_live_groq_env()
        from evidiff.config import load_config

        config = load_config()
        client = config.build_groq_client()
        client.rate_limiter = __import__(
            "evidiff.runtime.rate_limit", fromlist=["RateLimiter"]
        ).RateLimiter(requests_per_second=budget.requests_per_second, burst=3)
        client.max_retries = budget.max_retries
        client._client = __import__("httpx", fromlist=["AsyncClient"]).AsyncClient(
            base_url=client.base_url,
            headers={
                "Authorization": f"Bearer {client.api_key}",
                "Content-Type": "application/json",
            },
            timeout=budget.timeout_seconds,
        )
    else:
        # When a pre-built client is provided (e.g., in tests), skip env checks.
        # The caller has already validated credentials.
        pass

    registry = _build_smoke_registry()
    provider_to_registry = {
        _safe_provider_name(tool.name): tool.name for tool in registry.all_specs()
    }
    result.tool_name_mapping = provider_to_registry

    try:
        # --- Step 1: Provider-safe tool name mapping ---
        with tracer.start_span("smoke.tool_name_mapping", {
            "provider_to_registry": json.dumps(provider_to_registry),
        }) as span:
            step1_ok = True
            step1_detail = f"Mapped {len(provider_to_registry)} provider names to registry names"
            for prov, reg in provider_to_registry.items():
                if "." in prov:
                    step1_ok = False
                    step1_detail = f"Provider name {prov!r} still contains dots"
                    break
                if not registry.has(reg):
                    step1_ok = False
                    step1_detail = f"Registry name {reg!r} not found in registry"
                    break
            result.steps.append(SmokeStep(
                name="tool_name_mapping",
                ok=step1_ok,
                detail=step1_detail,
            ))
            if not step1_ok:
                result.error = step1_detail
                return result

        # --- Step 2: Tool-selection request ---
        with tracer.start_span("smoke.tool_selection_request") as span:
            if request_count >= budget.max_requests:
                result.error = f"Budget exceeded: {budget.max_requests} max requests"
                return result

            event_id = _new_event_id()
            events.append(ModelCallEvent(
                event_type=EventType.MODEL_CALL,
                event_id=event_id,
                run_id=run_id,
                visible_tool_names=registry.all_names(),
            ))

            tools = registry.all_specs()
            decision = await asyncio.wait_for(
                client.next_action(
                    "Use dependency.compare_versions to compare current version "
                    "1.0.0 with target version 2.0.0.",
                    tools,
                ),
                timeout=budget.timeout_seconds,
            )
            request_count += 1

            events.append(ModelResponseEvent(
                event_type=EventType.MODEL_RESPONSE,
                run_id=run_id,
                decision=decision.model_dump(),
            ))

            step2_ok = decision.is_tool_call()
            if step2_ok:
                step2_detail = f"Model selected tool: {decision.tool_name}"
                span.set_attribute("selected_tool", decision.tool_name or "")
            else:
                step2_detail = f"Model returned final result instead of tool call: {decision.final}"
                step2_ok = False

            result.steps.append(SmokeStep(
                name="tool_selection_request",
                ok=step2_ok,
                detail=step2_detail,
                provider_tool_name=None,
                registry_tool_name=decision.tool_name,
            ))
            if not step2_ok:
                result.error = step2_detail
                result.request_count = request_count
                result.total_duration_ms = (time.monotonic() - start_time) * 1000
                return result

        # --- Step 3: Structured-output request ---
        with tracer.start_span("smoke.structured_output_request") as span:
            if request_count >= budget.max_requests:
                result.error = f"Budget exceeded: {budget.max_requests} max requests"
                return result

            schema = {
                "type": "object",
                "properties": {
                    "tokens": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                },
                "required": ["tokens"],
                "additionalProperties": False,
            }

            structured = await asyncio.wait_for(
                client.structured_output(
                    "Tokenize this text: 'hello world foo bar'",
                    schema,
                ),
                timeout=budget.timeout_seconds,
            )
            request_count += 1

            step3_ok = isinstance(structured, dict) and "tokens" in structured
            if step3_ok:
                step3_detail = f"Structured output returned tokens: {structured['tokens']}"
                span.set_attribute("tokens", str(structured.get("tokens", [])))
            else:
                step3_detail = f"Structured output missing 'tokens' key: {structured}"
                step3_ok = False

            result.steps.append(SmokeStep(
                name="structured_output_request",
                ok=step3_ok,
                detail=step3_detail,
            ))
            if not step3_ok:
                result.error = step3_detail
                result.request_count = request_count
                result.total_duration_ms = (time.monotonic() - start_time) * 1000
                return result

        result.ok = True

    except RateLimitExceededError as e:
        result.error = f"Rate limit exceeded: {e}"
        result.steps.append(SmokeStep(name="error", ok=False, detail=result.error))
    except MissingCredentials:
        raise
    except asyncio.TimeoutError:
        result.error = f"Request timed out after {budget.timeout_seconds}s"
        result.steps.append(SmokeStep(name="error", ok=False, detail=result.error))
    except ModelOutputError as e:
        result.error = f"Model output error: {e}"
        result.steps.append(SmokeStep(name="error", ok=False, detail=result.error))
    except Exception as e:
        error_type = type(e).__name__
        result.error = f"Unexpected error ({error_type}): {e}"
        result.steps.append(SmokeStep(name="error", ok=False, detail=result.error))
    finally:
        result.request_count = request_count
        result.total_duration_ms = (time.monotonic() - start_time) * 1000
        try:
            await client.close()
        except Exception:
            pass

    return result


def _safe_provider_name(registry_name: str) -> str:
    """Map dotted registry names to provider-safe names (no dots)."""
    return registry_name.replace(".", "__")
