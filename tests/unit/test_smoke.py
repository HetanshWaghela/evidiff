"""Mocked tests for the Groq smoke path.

All tests use mocked HTTP responses. No network access, no credentials required.
Tests failure scenarios: 401, 403, 429, timeout, 5xx, malformed args, unknown tool, bad structured output.
"""

from __future__ import annotations

import asyncio
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from evidiff.runtime.errors import MissingCredentials
from evidiff.runtime.model_client import GroqModelClient
from evidiff.smoke import (
    SmokeBudget,
    _build_smoke_registry,
    _safe_provider_name,
    require_live_groq_env,
    run_groq_smoke,
)


def _mock_response(status_code: int = 200, json_data: dict | None = None, headers: dict | None = None):
    """Create a mock httpx.Response."""
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = json_data or {}
    response.headers = headers or {}
    if status_code >= 400 and status_code != 429:
        response.raise_for_status.side_effect = Exception(f"HTTP {status_code}")
    return response


def _make_client(max_retries: int = 0) -> GroqModelClient:
    """Create a GroqModelClient with mocked HTTP for testing."""
    client = GroqModelClient(
        api_key="test_key",
        base_url="https://api.groq.com/openai/v1",
        model_tool="test-model",
        model_structured="test-model",
        max_retries=max_retries,
        requests_per_second=100.0,
    )
    return client


def _success_tool_call_response(
    tool_name: str = "dependency__compare_versions",
    arguments: dict | str | None = None,
):
    """Mock response for a successful tool call."""
    if arguments is None:
        arguments = {"current": "1.0.0", "target": "2.0.0"}
    return _mock_response(200, {
        "choices": [{
            "message": {
                "tool_calls": [{
                    "function": {
                        "name": tool_name,
                        "arguments": arguments,
                    }
                }]
            }
        }]
    })


def _success_structured_response(data: dict):
    """Mock response for successful structured output."""
    return _mock_response(200, {
        "choices": [{
            "message": {
                "content": __import__("json").dumps(data),
            }
        }]
    })


# --- Environment guard tests ---


class TestRequireLiveGroqEnv:
    def test_raises_when_flag_missing(self) -> None:
        os.environ.pop("EVIDIFF_LIVE_GROQ", None)
        with pytest.raises(MissingCredentials, match="EVIDIFF_LIVE_GROQ=1"):
            require_live_groq_env()

    def test_raises_when_flag_wrong_value(self) -> None:
        os.environ["EVIDIFF_LIVE_GROQ"] = "true"
        try:
            with pytest.raises(MissingCredentials, match="EVIDIFF_LIVE_GROQ=1"):
                require_live_groq_env()
        finally:
            os.environ.pop("EVIDIFF_LIVE_GROQ", None)

    def test_raises_when_no_credentials(self) -> None:
        """With EVIDIFF_LIVE_GROQ=1 but no API key, raises MissingCredentials."""
        os.environ["EVIDIFF_LIVE_GROQ"] = "1"
        os.environ.pop("GROQ_API_KEY", None)
        try:
            with patch("evidiff.config.GroqConfig") as mock_config_cls:
                mock_cfg = MagicMock()
                mock_cfg.has_credentials.return_value = False
                mock_config_cls.return_value = mock_cfg
                with pytest.raises(MissingCredentials, match="GROQ_API_KEY"):
                    require_live_groq_env()
        finally:
            os.environ.pop("EVIDIFF_LIVE_GROQ", None)


# --- Provider name mapping tests ---


class TestProviderNameMapping:
    def test_dots_replaced_with_double_underscore(self) -> None:
        assert _safe_provider_name("test.echo") == "test__echo"
        assert _safe_provider_name("migration.extract_rules") == "migration__extract_rules"

    def test_no_dots_unchanged(self) -> None:
        assert _safe_provider_name("echo") == "echo"


class TestSmokeRegistryMapping:
    def test_all_names_map_to_no_dots(self) -> None:
        registry = _build_smoke_registry()
        for spec in registry.all_specs():
            provider_name = _safe_provider_name(spec.name)
            assert "." not in provider_name, f"Provider name {provider_name} contains dots"

    def test_all_provider_names_resolve_back_to_registry(self) -> None:
        registry = _build_smoke_registry()
        for spec in registry.all_specs():
            provider_name = _safe_provider_name(spec.name)
            assert provider_name.replace("__", ".") == spec.name

    def test_registry_has_three_tools(self) -> None:
        registry = _build_smoke_registry()
        assert registry.tool_count() == 3
        assert registry.has("dependency.compare_versions")
        assert registry.has("research.dedupe_sources")
        assert registry.has("migration.classify_breaking_changes")


# --- Success case ---


class TestSmokeSuccess:
    @pytest.mark.asyncio
    async def test_successful_smoke(self) -> None:
        """Full smoke path with mocked Groq responses succeeds."""
        client = _make_client()
        client._client.post = AsyncMock(side_effect=[
            _success_tool_call_response(),
            _success_structured_response({"tokens": ["hello", "world"]}),
        ])

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, timeout_seconds=5.0),
            allow_network=True,
        )

        assert result.ok is True
        assert result.error is None
        assert result.request_count == 2
        assert len(result.steps) == 3  # mapping + tool selection + structured output
        assert result.steps[0].name == "tool_name_mapping"
        assert result.steps[0].ok is True
        assert result.steps[1].name == "tool_selection_request"
        assert result.steps[1].ok is True
        assert result.steps[1].registry_tool_name == "dependency.compare_versions"
        assert result.steps[2].name == "structured_output_request"
        assert result.steps[2].ok is True


# --- Failure scenario tests ---


class TestSmokeFailure401:
    @pytest.mark.asyncio
    async def test_401_authentication_failure(self) -> None:
        """401 from Groq fails with actionable error."""
        client = _make_client()
        resp = _mock_response(401, {"error": {"message": "Invalid API key"}})
        resp.raise_for_status.side_effect = Exception("HTTP 401")
        client._client.post = AsyncMock(return_value=resp)

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, max_retries=0),
            allow_network=True,
        )

        assert result.ok is False
        assert result.error is not None
        assert "error" in [s.name for s in result.steps]


class TestSmokeFailure403:
    @pytest.mark.asyncio
    async def test_403_forbidden_failure(self) -> None:
        """403 from Groq fails with actionable error."""
        client = _make_client()
        resp = _mock_response(403, {"error": {"message": "Forbidden"}})
        resp.raise_for_status.side_effect = Exception("HTTP 403")
        client._client.post = AsyncMock(return_value=resp)

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, max_retries=0),
            allow_network=True,
        )

        assert result.ok is False
        assert result.error is not None


class TestSmokeFailure429:
    @pytest.mark.asyncio
    async def test_429_with_retry_after(self) -> None:
        """429 with Retry-After raises RateLimitExceededError."""
        client = _make_client()
        resp = _mock_response(429, headers={"retry-after": "2.5"})
        client._client.post = AsyncMock(return_value=resp)

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, max_retries=0),
            allow_network=True,
        )

        assert result.ok is False
        assert "Rate limit" in (result.error or "")

    @pytest.mark.asyncio
    async def test_429_without_retry_after(self) -> None:
        """429 without Retry-After still fails gracefully."""
        client = _make_client()
        resp = _mock_response(429)
        client._client.post = AsyncMock(return_value=resp)

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, max_retries=0),
            allow_network=True,
        )

        assert result.ok is False


class TestSmokeTimeout:
    @pytest.mark.asyncio
    async def test_timeout_failure(self) -> None:
        """Timeout from Groq fails with timeout error."""
        client = _make_client()
        client._client.post = AsyncMock(side_effect=asyncio.TimeoutError)

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, timeout_seconds=0.1, max_retries=0),
            allow_network=True,
        )

        assert result.ok is False
        assert result.error is not None


class TestSmokeTransient5xx:
    @pytest.mark.asyncio
    async def test_500_server_error(self) -> None:
        """500 from Groq fails with error after retries exhausted."""
        client = _make_client(max_retries=0)
        resp = _mock_response(500, {"error": {"message": "Internal server error"}})
        resp.raise_for_status.side_effect = Exception("HTTP 500")
        client._client.post = AsyncMock(return_value=resp)

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, max_retries=0),
            allow_network=True,
        )

        assert result.ok is False
        assert result.error is not None

    @pytest.mark.asyncio
    async def test_503_service_unavailable(self) -> None:
        """503 from Groq fails with error."""
        client = _make_client(max_retries=0)
        resp = _mock_response(503, {"error": {"message": "Service unavailable"}})
        resp.raise_for_status.side_effect = Exception("HTTP 503")
        client._client.post = AsyncMock(return_value=resp)

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, max_retries=0),
            allow_network=True,
        )

        assert result.ok is False


class TestSmokeMalformedToolArguments:
    @pytest.mark.asyncio
    async def test_malformed_json_arguments(self) -> None:
        """Malformed JSON in tool call arguments causes ModelOutputError."""
        client = _make_client()
        resp = _mock_response(200, {
            "choices": [{
                "message": {
                    "tool_calls": [{
                        "function": {
                            "name": "test__echo",
                            "arguments": "not valid json {{{",
                        }
                    }]
                }
            }]
        })
        client._client.post = AsyncMock(return_value=resp)

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, max_retries=0),
            allow_network=True,
        )

        assert result.ok is False
        assert result.error is not None
        assert "Model output error" in result.error or "Groq API error" in result.error


class TestSmokeUnknownProviderToolName:
    @pytest.mark.asyncio
    async def test_unknown_tool_name_in_response(self) -> None:
        """Tool name from Groq not in registry still returns the raw name."""
        client = _make_client()
        resp = _mock_response(200, {
            "choices": [{
                "message": {
                    "tool_calls": [{
                        "function": {
                            "name": "unknown__tool",
                            "arguments": {"x": 1},
                        }
                    }]
                }
            }]
        })
        client._client.post = AsyncMock(return_value=resp)

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, max_retries=0),
            allow_network=True,
        )

        # Step 1 (tool selection) succeeds - model returned a tool call
        # unknown__tool is not in the registry mapping, so it stays as the raw provider name
        tool_step = result.steps[1] if len(result.steps) > 1 else None
        assert tool_step is not None
        assert tool_step.registry_tool_name == "unknown__tool"  # not in registry, stays raw


class TestSmokeStructuredOutputValidation:
    @pytest.mark.asyncio
    async def test_structured_output_missing_key(self) -> None:
        """Structured output missing expected 'tokens' key fails validation."""
        client = _make_client()
        client._client.post = AsyncMock(side_effect=[
            _success_tool_call_response(),
            _success_structured_response({"wrong_key": "value"}),
        ])

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, max_retries=0),
            allow_network=True,
        )

        assert result.ok is False
        assert len(result.steps) >= 3
        structured_step = result.steps[2]
        assert structured_step.name == "structured_output_request"
        assert structured_step.ok is False
        assert "tokens" in structured_step.detail.lower() or "missing" in structured_step.detail.lower()

    @pytest.mark.asyncio
    async def test_structured_output_not_dict(self) -> None:
        """Structured output that is not valid JSON fails with ModelOutputError."""
        client = _make_client()
        client._client.post = AsyncMock(side_effect=[
            _success_tool_call_response("test__echo", {"message": "hello"}),
            _mock_response(200, {
                "choices": [{
                    "message": {
                        "content": "not a dict at all",
                    }
                }]
            }),
        ])

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, max_retries=0),
            allow_network=True,
        )

        assert result.ok is False
        assert result.error is not None
        # The error is caught as ModelOutputError from JSON parsing failure
        assert "Model output error" in result.error


class TestSmokeBudgetExceeded:
    @pytest.mark.asyncio
    async def test_budget_exceeded_stops_requests(self) -> None:
        """Budget limit stops further requests."""
        client = _make_client()
        client._client.post = AsyncMock(return_value=_success_tool_call_response())

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=0, max_retries=0),
            allow_network=True,
        )

        assert result.ok is False
        assert result.request_count == 0


class TestSmokeNoNetworkPermission:
    @pytest.mark.asyncio
    async def test_no_network_permission_fails_fast(self) -> None:
        """Smoke without network permission fails fast."""
        os.environ["EVIDIFF_LIVE_GROQ"] = "1"
        try:
            with pytest.raises(MissingCredentials, match="Network permission"):
                await run_groq_smoke(
                    client=_make_client(),
                    budget=SmokeBudget(),
                    allow_network=False,
                )
        finally:
            os.environ.pop("EVIDIFF_LIVE_GROQ", None)


class TestSmokeNoCredentialsInOutput:
    @pytest.mark.asyncio
    async def test_api_key_not_in_error_messages(self) -> None:
        """API key never appears in error messages or results."""
        client = _make_client()
        resp = _mock_response(500)
        resp.raise_for_status.side_effect = Exception("HTTP 500")
        client._client.post = AsyncMock(return_value=resp)

        result = await run_groq_smoke(
            client=client,
            budget=SmokeBudget(max_requests=4, max_retries=0),
            allow_network=True,
        )

        result_str = str(result.to_dict())
        assert "test_key" not in result_str
        assert "api_key" not in result_str.lower() or "test_key" not in result_str.lower()
