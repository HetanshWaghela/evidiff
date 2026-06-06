"""Event models for Evidiff run events."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Union

from pydantic import BaseModel, Field


class EventType(str, Enum):
    RUN_STARTED = "run.started"
    RUN_COMPLETED = "run.completed"
    RUN_FAILED = "run.failed"
    STATE_TRANSITION = "state.transition"
    MODEL_CALL = "model.call"
    MODEL_RESPONSE = "model.response"
    TOOL_CALL = "tool.call"
    TOOL_RESULT = "tool.result"
    TOOL_ERROR = "tool.error"
    CONTEXT_COMPACTED = "context.compacted"
    SUBAGENT_SPAWNED = "subagent.spawned"
    SUBAGENT_RESULT = "subagent.result"


def _new_event_id() -> str:
    return uuid.uuid4().hex[:16]


def _now() -> datetime:
    return datetime.now(timezone.utc)


class EventRef(BaseModel):
    """Reference to an event by ID."""

    event_id: str


class BaseEvent(BaseModel):
    """Base event with common fields."""

    event_id: str = Field(default_factory=_new_event_id)
    event_type: EventType
    timestamp: datetime = Field(default_factory=_now)
    run_id: str
    parent_run_id: str | None = None


class RunStartedEvent(BaseEvent):
    event_type: EventType = EventType.RUN_STARTED
    goal: str
    budget_steps: int
    # Human-readable model-execution mode (e.g. "LIVE · OPENCODE/DEEPSEEK" or
    # "DETERMINISTIC REPLAY"), recorded so the viewer header can state truthfully
    # whether the run was driven by a live model or a scripted client.
    mode: str = ""


class RunCompletedEvent(BaseEvent):
    event_type: EventType = EventType.RUN_COMPLETED
    final_status: str
    tool_call_count: int
    subagent_count: int


class RunFailedEvent(BaseEvent):
    event_type: EventType = EventType.RUN_FAILED
    error_type: str
    error_message: str


class StateTransitionEvent(BaseEvent):
    event_type: EventType = EventType.STATE_TRANSITION
    from_state: str
    to_state: str
    gate_passed: bool
    gate_details: str | None = None


class ModelCallEvent(BaseEvent):
    event_type: EventType = EventType.MODEL_CALL
    visible_tool_names: list[str]
    prompt_tokens_estimate: int | None = None


class ModelResponseEvent(BaseEvent):
    event_type: EventType = EventType.MODEL_RESPONSE
    decision: dict[str, Any]


class ToolCallEvent(BaseEvent):
    event_type: EventType = EventType.TOOL_CALL
    tool_name: str
    arguments: dict[str, Any]
    decision_event_id: str | None = None


class ToolResultEvent(BaseEvent):
    event_type: EventType = EventType.TOOL_RESULT
    tool_name: str
    result: dict[str, Any]
    tool_call_event_id: str | None = None


class ToolErrorEvent(BaseEvent):
    event_type: EventType = EventType.TOOL_ERROR
    tool_name: str
    error_type: str
    error_message: str
    tool_call_event_id: str | None = None


class ContextCompactedEvent(BaseEvent):
    event_type: EventType = EventType.CONTEXT_COMPACTED
    artifact_refs: list[str]
    events_compacted: int
    tokens_saved_estimate: int | None = None


class SubagentSpawnedEvent(BaseEvent):
    event_type: EventType = EventType.SUBAGENT_SPAWNED
    child_run_id: str
    agent_name: str
    task: str
    allowed_tools: list[str]


class SubagentResultEvent(BaseEvent):
    event_type: EventType = EventType.SUBAGENT_RESULT
    child_run_id: str
    agent_name: str
    final_status: str
    tool_call_count: int
    result_artifact_id: str | None = None


RunEvent = Union[
    RunStartedEvent,
    RunCompletedEvent,
    RunFailedEvent,
    StateTransitionEvent,
    ModelCallEvent,
    ModelResponseEvent,
    ToolCallEvent,
    ToolResultEvent,
    ToolErrorEvent,
    ContextCompactedEvent,
    SubagentSpawnedEvent,
    SubagentResultEvent,
]
