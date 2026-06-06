"""Typed errors for Evidiff runtime."""

from __future__ import annotations


class EvidiffError(Exception):
    """Base error for all Evidiff errors."""


class ToolNotFoundError(EvidiffError):
    """Raised when a tool name is not found in the registry."""

    def __init__(self, tool_name: str) -> None:
        self.tool_name = tool_name
        super().__init__(f"Tool not found: {tool_name}")


class ToolInputValidationError(EvidiffError):
    """Raised when tool input fails Pydantic validation."""

    def __init__(self, tool_name: str, detail: str) -> None:
        self.tool_name = tool_name
        self.detail = detail
        super().__init__(f"Input validation failed for {tool_name}: {detail}")


class ToolOutputValidationError(EvidiffError):
    """Raised when tool output fails Pydantic validation."""

    def __init__(self, tool_name: str, detail: str) -> None:
        self.tool_name = tool_name
        self.detail = detail
        super().__init__(f"Output validation failed for {tool_name}: {detail}")


class PolicyDeniedError(EvidiffError):
    """Raised when a tool execution is denied by policy."""

    def __init__(self, tool_name: str, reason: str) -> None:
        self.tool_name = tool_name
        self.reason = reason
        super().__init__(f"Policy denied for {tool_name}: {reason}")


class ToolTimeoutError(EvidiffError):
    """Raised when a tool execution times out."""

    def __init__(self, tool_name: str, timeout_seconds: int) -> None:
        self.tool_name = tool_name
        self.timeout_seconds = timeout_seconds
        super().__init__(f"Tool {tool_name} timed out after {timeout_seconds}s")


class RateLimitExceededError(EvidiffError):
    """Raised when rate limit is exceeded."""

    def __init__(self, retry_after: float | None = None) -> None:
        self.retry_after = retry_after
        super().__init__(f"Rate limit exceeded, retry after {retry_after}s")


class ModelOutputError(EvidiffError):
    """Raised when model output is malformed or unparseable."""

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(f"Model output error: {detail}")


class ContextOverflowError(EvidiffError):
    """Raised when context exceeds token budget."""

    def __init__(self, detail: str = "Context overflow") -> None:
        super().__init__(detail)


class SubagentFailedError(EvidiffError):
    """Raised when a subagent run fails."""

    def __init__(self, child_run_id: str, reason: str) -> None:
        self.child_run_id = child_run_id
        self.reason = reason
        super().__init__(f"Subagent {child_run_id} failed: {reason}")


class EvidenceLinkError(EvidiffError):
    """Raised when evidence graph path is incomplete."""

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(f"Evidence link error: {detail}")


class UnprovenPatchError(EvidiffError):
    """Raised when a patch is attempted without complete evidence."""

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(f"Unproven patch: {detail}")


class ConfigError(EvidiffError):
    """Raised when configuration is invalid or incomplete."""


class MissingCredentials(ConfigError):
    """Raised when required credentials (e.g., GROQ_API_KEY) are missing."""


class InvalidConfigValue(ConfigError):
    """Raised when a configuration value is invalid (bad URL, bad boolean, etc.)."""

    def __init__(self, key: str, detail: str) -> None:
        self.key = key
        self.detail = detail
        super().__init__(f"Invalid config for {key}: {detail}")
