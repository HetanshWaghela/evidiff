"""Model client abstraction, FakeModelClient, and GroqModelClient."""

from __future__ import annotations

import json
from typing import Any

import httpx
from pydantic import BaseModel, Field

from evidiff.runtime.errors import ModelOutputError, RateLimitExceededError
from evidiff.runtime.registry import ToolSpec


class FinalResult(BaseModel):
    """Result when the model decides to stop."""

    summary: str = ""
    status: str = "completed"


class AgentDecision(BaseModel):
    """Model-shaped decision: either call a tool or produce a final result."""

    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    final: FinalResult | None = None

    def is_tool_call(self) -> bool:
        return self.tool_name is not None and self.final is None

    def is_final(self) -> bool:
        return self.final is not None


class ModelClient:
    """Abstract base for model clients."""

    async def next_action(
        self,
        prompt: str,
        tools: list[ToolSpec],
    ) -> AgentDecision:
        """Return a decision from the model."""
        raise NotImplementedError


class FakeModelClient(ModelClient):
    """Deterministic model client that replays a scripted decision sequence."""

    def __init__(self, decisions: list[AgentDecision] | None = None) -> None:
        self._decisions = list(decisions or [])
        self._index = 0
        self.call_count = 0

    async def next_action(
        self,
        prompt: str,
        tools: list[ToolSpec],
    ) -> AgentDecision:
        self.call_count += 1
        if self._index >= len(self._decisions):
            return AgentDecision(final=FinalResult(summary="Script exhausted", status="completed"))
        decision = self._decisions[self._index]
        self._index += 1
        return decision


class GroqModelClient(ModelClient):
    """Groq API client with OpenAI-compatible interface.

    Supports two separate code paths:
    1. Tool-use calls: Groq local tool calling with tool_choice="auto"
    2. Structured output calls: Strict JSON schema output (separate endpoint)

    These must NOT be combined in a single request.
    """

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "https://api.groq.com/openai/v1",
        model_tool: str = "openai/gpt-oss-120b",
        model_structured: str = "openai/gpt-oss-120b",
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model_tool = model_tool
        self.model_structured = model_structured
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )
        self._retry_after: float | None = None

    async def next_action(
        self,
        prompt: str,
        tools: list[ToolSpec],
    ) -> AgentDecision:
        """Get next action from Groq using local tool calling."""
        openai_tools = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.input_model.model_json_schema(),
                },
            }
            for t in tools
        ]

        payload = {
            "model": self.model_tool,
            "messages": [{"role": "user", "content": prompt}],
            "tools": openai_tools,
            "tool_choice": "auto",
        }

        try:
            response = await self._client.post("/chat/completions", json=payload)

            if response.status_code == 429:
                retry_after = response.headers.get("retry-after")
                self._retry_after = float(retry_after) if retry_after else None
                raise RateLimitExceededError(retry_after=self._retry_after)

            response.raise_for_status()
            data = response.json()

            choice = data["choices"][0]
            message = choice["message"]

            if message.get("tool_calls"):
                tool_call = message["tool_calls"][0]
                func = tool_call["function"]
                args = json.loads(func["arguments"]) if isinstance(func["arguments"], str) else func["arguments"]
                return AgentDecision(
                    tool_name=func["name"],
                    arguments=args,
                )
            else:
                content = message.get("content", "")
                return AgentDecision(
                    final=FinalResult(summary=content, status="completed"),
                )

        except RateLimitExceededError:
            raise
        except Exception as e:
            raise ModelOutputError(f"Groq API error: {e}")

    async def structured_output(
        self,
        prompt: str,
        schema: dict[str, Any],
    ) -> dict[str, Any]:
        """Get structured output from Groq (separate from tool use)."""
        payload = {
            "model": self.model_structured,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "structured_output",
                    "strict": True,
                    "schema": schema,
                },
            },
        }

        try:
            response = await self._client.post("/chat/completions", json=payload)

            if response.status_code == 429:
                retry_after = response.headers.get("retry-after")
                self._retry_after = float(retry_after) if retry_after else None
                raise RateLimitExceededError(retry_after=self._retry_after)

            response.raise_for_status()
            data = response.json()

            content = data["choices"][0]["message"]["content"]
            return json.loads(content)

        except RateLimitExceededError:
            raise
        except json.JSONDecodeError as e:
            raise ModelOutputError(f"Failed to parse structured output: {e}")
        except Exception as e:
            raise ModelOutputError(f"Groq structured output error: {e}")

    async def close(self) -> None:
        await self._client.aclose()
