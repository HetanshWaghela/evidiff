"""Model client abstraction, FakeModelClient, and GroqModelClient."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
from pydantic import BaseModel, Field

from evidiff.runtime.errors import ModelOutputError, RateLimitExceededError
from evidiff.runtime.rate_limit import RateLimiter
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

    # Human-readable execution mode surfaced in the run ledger / viewer header.
    mode: str = "UNKNOWN"

    async def next_action(
        self,
        prompt: str,
        tools: list[ToolSpec],
        force_tool: str | None = None,
    ) -> AgentDecision:
        """Return a decision from the model."""
        raise NotImplementedError


class FakeModelClient(ModelClient):
    """Deterministic model client that replays a scripted decision sequence."""

    mode = "DETERMINISTIC REPLAY"

    def __init__(self, decisions: list[AgentDecision] | None = None) -> None:
        self._decisions = list(decisions or [])
        self._index = 0
        self.call_count = 0

    async def next_action(
        self,
        prompt: str,
        tools: list[ToolSpec],
        force_tool: str | None = None,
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
        max_retries: int = 2,
        requests_per_second: float = 5.0,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model_tool = model_tool
        self.model_structured = model_structured
        self.mode = f"LIVE · GROQ · {model_tool}"
        self.max_retries = max_retries
        self.rate_limiter = RateLimiter(requests_per_second=requests_per_second, burst=5)
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )
        self._retry_after: float | None = None

    async def _post_with_retry(self, payload: dict[str, Any]) -> httpx.Response:
        """Rate-limit and retry transient failures (429, 5xx, transport errors)."""
        delay = 0.5
        for attempt in range(self.max_retries + 1):
            await self.rate_limiter.acquire()
            try:
                response = await self._client.post("/chat/completions", json=payload)
            except httpx.RequestError as exc:
                # Connection/read/protocol blips are transient: retry with backoff
                # instead of failing the whole run on a single network hiccup.
                if attempt == self.max_retries:
                    raise ModelOutputError(
                        f"Transport error after {attempt + 1} attempts: "
                        f"{type(exc).__name__}: {exc}"
                    )
                await asyncio.sleep(delay)
                delay = min(delay * 2, 8.0)
                continue
            self.rate_limiter.update_from_headers(dict(response.headers))
            if response.status_code != 429 and response.status_code < 500:
                return response
            retry_after = response.headers.get("retry-after")
            self._retry_after = float(retry_after) if retry_after else None
            if attempt == self.max_retries:
                if response.status_code == 429:
                    raise RateLimitExceededError(retry_after=self._retry_after)
                response.raise_for_status()
            await asyncio.sleep(self._retry_after if self._retry_after is not None else delay)
            delay = min(delay * 2, 8.0)
        raise ModelOutputError("Groq retry loop exhausted")

    async def next_action(
        self,
        prompt: str,
        tools: list[ToolSpec],
        force_tool: str | None = None,
    ) -> AgentDecision:
        """Get next action from Groq using local tool calling.

        If ``force_tool`` (a registry tool name) is given and visible, the
        provider is constrained to call exactly that function — a progress
        guardrail for weaker models that otherwise stall. The model still
        chooses the arguments.
        """
        provider_to_registry = {
            _provider_tool_name(tool.name): tool.name
            for tool in tools
        }
        openai_tools = [
            {
                "type": "function",
                "function": {
                    "name": _provider_tool_name(t.name),
                    "description": f"{t.name}: {t.description}",
                    "parameters": t.input_model.model_json_schema(),
                },
            }
            for t in tools
        ]

        # NOTE: thinking/reasoning models (e.g. DeepSeek) reject a specific-
        # function tool_choice ("Thinking mode does not support this
        # tool_choice"), so we always use "auto". To constrain the model to a
        # particular tool, the caller narrows the `tools` list to that one tool.
        payload = {
            "model": self.model_tool,
            "messages": [{"role": "user", "content": prompt}],
            "tools": openai_tools,
            "tool_choice": "auto",
            # Deterministic, obedient tool selection: weaker models otherwise
            # wander and re-run completed steps instead of advancing the pipeline.
            "temperature": 0,
        }

        try:
            response = await self._post_with_retry(payload)

            if response.status_code == 429:
                retry_after = response.headers.get("retry-after")
                self._retry_after = float(retry_after) if retry_after else None
                raise RateLimitExceededError(retry_after=self._retry_after)

            if response.status_code == 400:
                # Groq does server-side tool-call validation and returns 400
                # with code="tool_use_failed" when the model hallucinated a
                # tool name not in our tools list.  This is a recoverable model
                # mistake: extract the attempted call from failed_generation and
                # return it as an AgentDecision so the agent loop can reject the
                # unknown tool and let the model retry.
                try:
                    err_body = response.json()
                    err_obj = err_body.get("error", {})
                    if err_obj.get("code") == "tool_use_failed":
                        failed_gen = err_obj.get("failed_generation", "")
                        try:
                            parsed = json.loads(failed_gen) if failed_gen else {}
                            raw_name = parsed.get("name", "__invalid_tool__")
                            # Map back through provider→registry if possible
                            tool_name = provider_to_registry.get(raw_name, raw_name)
                            raw_args = parsed.get("arguments", {})
                            args = (
                                json.loads(raw_args)
                                if isinstance(raw_args, str) and raw_args
                                else (raw_args if isinstance(raw_args, dict) else {})
                            )
                        except (json.JSONDecodeError, TypeError):
                            tool_name = "__invalid_tool__"
                            args = {}
                        return AgentDecision(tool_name=tool_name, arguments=args)
                except Exception:
                    pass
                # Other 400s (auth, bad schema, etc.) are fatal.
                raise ModelOutputError(
                    f"Groq API {response.status_code}: {response.text[:800]}"
                )

            if response.status_code >= 400:
                # Surface Groq's actual error body instead of a bare status line.
                raise ModelOutputError(
                    f"Groq API {response.status_code}: {response.text[:800]}"
                )
            data = response.json()

            choice = data["choices"][0]
            message = choice["message"]

            if message.get("tool_calls"):
                tool_call = message["tool_calls"][0]
                func = tool_call["function"]
                args = json.loads(func["arguments"]) if isinstance(func["arguments"], str) else func["arguments"]
                return AgentDecision(
                    tool_name=provider_to_registry.get(func["name"], func["name"]),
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
            response = await self._post_with_retry(payload)

            if response.status_code == 429:
                retry_after = response.headers.get("retry-after")
                self._retry_after = float(retry_after) if retry_after else None
                raise RateLimitExceededError(retry_after=self._retry_after)

            if response.status_code >= 400:
                raise ModelOutputError(
                    f"Groq API {response.status_code}: {response.text[:800]}"
                )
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


class OpenCodeModelClient(GroqModelClient):
    """OpenAI-compatible client for the opencode Zen gateway.

    opencode Zen exposes an OpenAI-compatible `/chat/completions` endpoint
    (https://opencode.ai/zen/v1) that supports tool calling and JSON-schema
    structured output, so we reuse the entire OpenAI-compatible request path
    from GroqModelClient and only change the defaults (base URL + model).

    Default model is DeepSeek V4 Flash. For the "opencode go" endpoint, pass
    base_url="https://opencode.ai/zen/go/v1" and the corresponding model.
    """

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "https://opencode.ai/zen/v1",
        model_tool: str = "deepseek-v4-flash",
        model_structured: str = "deepseek-v4-flash",
        max_retries: int = 2,
        requests_per_second: float = 5.0,
    ) -> None:
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            model_tool=model_tool,
            model_structured=model_structured,
            max_retries=max_retries,
            requests_per_second=requests_per_second,
        )
        self.mode = f"LIVE · OPENCODE/DEEPSEEK · {model_tool}"


def _provider_tool_name(registry_name: str) -> str:
    """Map dotted registry names to OpenAI-compatible function names."""
    return registry_name.replace(".", "__")
