"""Live Groq smoke test.

Requires:
  - EVIDIFF_LIVE_GROQ=1 environment variable
  - GROQ_API_KEY set in environment or .env

Run: EVIDIFF_LIVE_GROQ=1 python -m pytest tests/live -v

Skipped by default when EVIDIFF_LIVE_GROQ is not set.
"""

from __future__ import annotations

import os

import pytest

from evidiff.smoke import SmokeBudget, run_groq_smoke

live_groq = pytest.mark.skipif(
    os.environ.get("EVIDIFF_LIVE_GROQ", "") != "1",
    reason="Set EVIDIFF_LIVE_GROQ=1 to run live Groq smoke tests",
)


@live_groq
@pytest.mark.asyncio
async def test_live_groq_smoke_bounded() -> None:
    """Run the bounded live Groq smoke path against the real API.

    Verifies:
    - Tool-selection request returns a valid tool call.
    - Structured-output request returns valid JSON with expected schema.
    - Provider-safe tool names map back to canonical registry names.
    - Strict budget bounds are respected.
    """
    budget = SmokeBudget(
        max_requests=4,
        timeout_seconds=30.0,
        requests_per_second=2.0,
        max_retries=1,
    )

    result = await run_groq_smoke(
        budget=budget,
        allow_network=True,
    )

    # Validate result structure
    assert result.ok is True, f"Smoke failed: {result.error}"
    assert result.request_count >= 2
    assert result.total_duration_ms > 0

    # Validate tool name mapping
    assert len(result.tool_name_mapping) >= 3
    for provider_name, registry_name in result.tool_name_mapping.items():
        assert "." not in provider_name, f"Provider name {provider_name} contains dots"
        assert registry_name in [
            "test.echo", "research.extract_source_cards", "migration.extract_rules"
        ]

    # Validate steps
    step_names = [s.name for s in result.steps]
    assert "tool_name_mapping" in step_names
    assert "tool_selection_request" in step_names
    assert "structured_output_request" in step_names

    # Verify no secrets in output
    result_str = str(result.to_dict())
    from evidiff.config import GroqConfig
    cfg = GroqConfig()
    if cfg.api_key:
        assert cfg.api_key not in result_str
