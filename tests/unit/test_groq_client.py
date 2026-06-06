"""Tests for GroqModelClient: mocked 429, malformed tool calls, structured output."""

from __future__ import annotations

import json

import pytest
from unittest.mock import AsyncMock, MagicMock

from evidiff.runtime.model_client import GroqModelClient
from evidiff.runtime.errors import RateLimitExceededError, ModelOutputError
from evidiff.runtime.registry import ToolSpec
from pydantic import BaseModel


class EchoInput(BaseModel):
    message: str = ""


class EchoOutput(BaseModel):
    echo: str = ""


def _mock_response(status_code: int = 200, json_data: dict | None = None, headers: dict | None = None):
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = json_data or {}
    response.headers = headers or {}
    if status_code >= 400:
        response.raise_for_status.side_effect = Exception(f"HTTP {status_code}")
    return response


class TestGroqModelClient:
    def setup_method(self) -> None:
        self.client = GroqModelClient(
            api_key="test_key",
            base_url="https://api.groq.com/openai/v1",
            model_tool="test-model",
            model_structured="test-model",
            max_retries=0,
        )

    @pytest.mark.asyncio
    async def test_tool_call_parsing(self) -> None:
        mock_resp = _mock_response(200, {
            "choices": [{
                "message": {
                    "tool_calls": [{
                        "function": {
                            "name": "test.echo",
                            "arguments": '{"message": "hi"}',
                        }
                    }]
                }
            }]
        })
        self.client._client.post = AsyncMock(return_value=mock_resp)

        tools = [ToolSpec(
            name="test.echo", namespace="test",
            input_model=EchoInput, output_model=EchoOutput,
        )]
        decision = await self.client.next_action("prompt", tools)

        assert decision.is_tool_call()
        assert decision.tool_name == "test.echo"
        assert decision.arguments == {"message": "hi"}

    @pytest.mark.asyncio
    async def test_dotted_registry_name_is_mapped_for_provider(self) -> None:
        mock_resp = _mock_response(200, {
            "choices": [{
                "message": {
                    "tool_calls": [{
                        "function": {
                            "name": "test__echo",
                            "arguments": '{"message": "mapped"}',
                        }
                    }]
                }
            }]
        })
        self.client._client.post = AsyncMock(return_value=mock_resp)
        tools = [ToolSpec(
            name="test.echo", namespace="test",
            input_model=EchoInput, output_model=EchoOutput,
        )]

        decision = await self.client.next_action("prompt", tools)
        payload = self.client._client.post.call_args.kwargs["json"]

        assert payload["tools"][0]["function"]["name"] == "test__echo"
        assert decision.tool_name == "test.echo"

    @pytest.mark.asyncio
    async def test_final_result_parsing(self) -> None:
        mock_resp = _mock_response(200, {
            "choices": [{
                "message": {
                    "content": "Done!",
                    "tool_calls": None,
                }
            }]
        })
        self.client._client.post = AsyncMock(return_value=mock_resp)

        decision = await self.client.next_action("prompt", [])

        assert decision.is_final()
        assert decision.final.summary == "Done!"

    @pytest.mark.asyncio
    async def test_429_raises_rate_limit_error(self) -> None:
        mock_resp = _mock_response(429, headers={"retry-after": "2.5"})
        self.client._client.post = AsyncMock(return_value=mock_resp)

        with pytest.raises(RateLimitExceededError) as exc_info:
            await self.client.next_action("prompt", [])
        assert exc_info.value.retry_after == 2.5

    @pytest.mark.asyncio
    async def test_429_without_retry_after(self) -> None:
        mock_resp = _mock_response(429)
        self.client._client.post = AsyncMock(return_value=mock_resp)

        with pytest.raises(RateLimitExceededError) as exc_info:
            await self.client.next_action("prompt", [])
        assert exc_info.value.retry_after is None

    @pytest.mark.asyncio
    async def test_malformed_tool_call_arguments(self) -> None:
        mock_resp = _mock_response(200, {
            "choices": [{
                "message": {
                    "tool_calls": [{
                        "function": {
                            "name": "test.echo",
                            "arguments": "not json",
                        }
                    }]
                }
            }]
        })
        self.client._client.post = AsyncMock(return_value=mock_resp)

        tools = [ToolSpec(
            name="test.echo", namespace="test",
            input_model=EchoInput, output_model=EchoOutput,
        )]
        # Malformed JSON raises ModelOutputError
        with pytest.raises(ModelOutputError, match="Groq API error"):
            await self.client.next_action("prompt", tools)

    @pytest.mark.asyncio
    async def test_structured_output_separate_from_tool_use(self) -> None:
        """Structured output must use a separate request, not combined with tool use."""
        mock_resp = _mock_response(200, {
            "choices": [{
                "message": {
                    "content": '{"result": "ok"}',
                }
            }]
        })
        self.client._client.post = AsyncMock(return_value=mock_resp)

        schema = {"type": "object", "properties": {"result": {"type": "string"}}}
        result = await self.client.structured_output("prompt", schema)

        assert result == {"result": "ok"}

        # Verify the request did NOT include tools parameter
        call_args = self.client._client.post.call_args
        payload = call_args[1]["json"] if "json" in call_args[1] else call_args[0][1]
        assert "tools" not in payload
        assert "response_format" in payload

    @pytest.mark.asyncio
    async def test_structured_output_429(self) -> None:
        mock_resp = _mock_response(429, headers={"retry-after": "1"})
        self.client._client.post = AsyncMock(return_value=mock_resp)

        with pytest.raises(RateLimitExceededError):
            await self.client.structured_output("prompt", {})

    @pytest.mark.asyncio
    async def test_structured_output_malformed_json(self) -> None:
        mock_resp = _mock_response(200, {
            "choices": [{"message": {"content": "not json"}}]
        })
        self.client._client.post = AsyncMock(return_value=mock_resp)

        with pytest.raises(ModelOutputError, match="Failed to parse"):
            await self.client.structured_output("prompt", {})

    @pytest.mark.asyncio
    async def test_tool_use_failed_400_is_recoverable(self) -> None:
        """Groq 400 with code=tool_use_failed must return AgentDecision, not raise."""
        failed_gen = json.dumps({
            "name": "repo.read_file",
            "arguments": {"path": "models.py", "repo_root": "/some/path"},
        })
        mock_resp = _mock_response(400, {
            "error": {
                "message": "Tool call validation failed: attempted to call tool 'repo.read_file' which was not in request.tools",
                "type": "invalid_request_error",
                "code": "tool_use_failed",
                "failed_generation": failed_gen,
            }
        })
        mock_resp.text = json.dumps(mock_resp.json.return_value)
        self.client._client.post = AsyncMock(return_value=mock_resp)

        tools = [ToolSpec(
            name="test.echo", namespace="test",
            input_model=EchoInput, output_model=EchoOutput,
        )]
        # Must NOT raise — returns a recoverable AgentDecision
        decision = await self.client.next_action("prompt", tools)

        assert decision.is_tool_call()
        assert decision.tool_name == "repo.read_file"
        assert decision.arguments.get("path") == "models.py"

    @pytest.mark.asyncio
    async def test_tool_use_failed_400_missing_failed_generation(self) -> None:
        """tool_use_failed with no failed_generation returns __invalid_tool__ decision."""
        mock_resp = _mock_response(400, {
            "error": {
                "message": "Tool call validation failed",
                "type": "invalid_request_error",
                "code": "tool_use_failed",
            }
        })
        mock_resp.text = json.dumps(mock_resp.json.return_value)
        self.client._client.post = AsyncMock(return_value=mock_resp)

        decision = await self.client.next_action("prompt", [])

        assert decision.is_tool_call()
        assert decision.tool_name == "__invalid_tool__"

    @pytest.mark.asyncio
    async def test_other_400_still_raises_model_output_error(self) -> None:
        """A 400 with a different code (e.g. auth error) must still raise ModelOutputError."""
        mock_resp = _mock_response(400, {
            "error": {
                "message": "Invalid API key",
                "type": "invalid_request_error",
                "code": "invalid_api_key",
            }
        })
        mock_resp.text = json.dumps(mock_resp.json.return_value)
        self.client._client.post = AsyncMock(return_value=mock_resp)

        with pytest.raises(ModelOutputError, match="Groq API 400"):
            await self.client.next_action("prompt", [])

    @pytest.mark.asyncio
    async def test_arguments_as_dict_not_string(self) -> None:
        """When Groq returns arguments as dict instead of string."""
        mock_resp = _mock_response(200, {
            "choices": [{
                "message": {
                    "tool_calls": [{
                        "function": {
                            "name": "test.echo",
                            "arguments": {"message": "hi"},
                        }
                    }]
                }
            }]
        })
        self.client._client.post = AsyncMock(return_value=mock_resp)

        tools = [ToolSpec(
            name="test.echo", namespace="test",
            input_model=EchoInput, output_model=EchoOutput,
        )]
        decision = await self.client.next_action("prompt", tools)
        assert decision.arguments == {"message": "hi"}
