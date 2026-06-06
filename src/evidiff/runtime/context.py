"""Context management: WorkingMemory model and context compaction."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from evidiff.runtime.events import (
    BaseEvent,
    ContextCompactedEvent,
    EventType,
)


class WorkingMemory(BaseModel):
    """Working memory for the agent runtime.

    Tracks active phase, completed steps, artifact refs, and recent tool digest.
    """

    goal: str = ""
    active_phase: str = "init"
    current_plan: list[str] = Field(default_factory=list)
    completed_steps: list[str] = Field(default_factory=list)
    accepted_sources: list[str] = Field(default_factory=list)
    migration_rules: list[str] = Field(default_factory=list)
    impact_graph_refs: list[str] = Field(default_factory=list)
    patch_refs: list[str] = Field(default_factory=list)
    verification_refs: list[str] = Field(default_factory=list)
    open_risks: list[str] = Field(default_factory=list)
    recent_tool_digest: list[str] = Field(default_factory=list)
    recent_result_digest: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)

    def add_completed_step(self, step: str) -> None:
        self.completed_steps.append(step)
        if len(self.completed_steps) > 50:
            self.completed_steps = self.completed_steps[-30:]

    def add_artifact_ref(self, artifact_id: str) -> None:
        if artifact_id not in self.artifact_ids:
            self.artifact_ids.append(artifact_id)

    def add_tool_digest(self, entry: str) -> None:
        self.recent_tool_digest.append(entry)
        if len(self.recent_tool_digest) > 20:
            self.recent_tool_digest = self.recent_tool_digest[-10:]

    def add_result_digest(self, entry: str) -> None:
        self.recent_result_digest.append(entry)
        if len(self.recent_result_digest) > 10:
            self.recent_result_digest = self.recent_result_digest[-5:]


class ContextManager:
    """Manages context compaction for long-horizon runs.

    Compaction policy:
    - Compact after N events or estimated token threshold.
    - Summarize old events into WorkingMemory.
    - Preserve lossless outputs as artifact IDs.
    - Emit context.compacted event.
    """

    def __init__(
        self,
        artifact_root: Path,
        max_events_before_compact: int = 30,
        max_tokens_estimate: int = 8000,
    ) -> None:
        self.artifact_root = artifact_root
        self.max_events_before_compact = max_events_before_compact
        self.max_tokens_estimate = max_tokens_estimate
        self.memory = WorkingMemory()
        self._compaction_count = 0
        self._last_compacted_event_count = 0

    def estimate_tokens(self, events: list[BaseEvent]) -> int:
        """Rough token estimate from events."""
        total = 0
        for event in events[-20:]:
            total += len(json.dumps(event.model_dump(), default=str)) // 4
        return total

    def should_compact(self, events: list[BaseEvent]) -> bool:
        """Check if compaction is needed."""
        pending = events[self._last_compacted_event_count:]
        if len(pending) >= self.max_events_before_compact:
            return True
        if self.estimate_tokens(pending) >= self.max_tokens_estimate:
            return True
        return False

    def compact(
        self,
        events: list[BaseEvent],
        run_id: str,
    ) -> ContextCompactedEvent:
        """Compact events into working memory.

        Preserves artifact refs and summarizes tool calls.
        """
        pending = events[self._last_compacted_event_count:]
        if not pending:
            return ContextCompactedEvent(
                run_id=run_id,
                artifact_refs=[],
                events_compacted=0,
                tokens_saved_estimate=0,
            )
        self._compaction_count += 1

        # Extract artifact refs from tool results
        artifact_refs: list[str] = []
        tool_calls = []
        for event in pending:
            if event.event_type == EventType.TOOL_RESULT:
                if hasattr(event, 'result') and isinstance(event.result, dict):
                    artifact_refs.extend(_find_artifact_refs(event.result))
            elif event.event_type == EventType.TOOL_CALL:
                tool_calls.append(event.tool_name)

        # Update working memory
        for ref in artifact_refs:
            self.memory.add_artifact_ref(ref)

        # Summarize recent tool calls
        recent_tools = tool_calls[-10:] if tool_calls else []
        self.memory.recent_tool_digest = recent_tools

        # Write compaction artifact
        compaction_data = {
            "compaction_number": self._compaction_count,
            "events_compacted": len(pending),
            "artifact_refs": sorted(set(artifact_refs)),
            "recent_tools": recent_tools,
            "memory_snapshot": self.memory.model_dump(),
        }

        self.artifact_root.mkdir(parents=True, exist_ok=True)
        compaction_file = self.artifact_root / f"compaction_{self._compaction_count}.json"
        compaction_file.write_text(json.dumps(compaction_data, indent=2))
        self._last_compacted_event_count = len(events)

        return ContextCompactedEvent(
            run_id=run_id,
            artifact_refs=sorted(set(artifact_refs)),
            events_compacted=len(pending),
            tokens_saved_estimate=self.estimate_tokens(pending),
        )

    def build_prompt(self, goal: str, visible_tool_names: list[str]) -> str:
        """Build a prompt from working memory for the model."""
        parts = [f"Goal: {goal}"]

        if self.memory.completed_steps:
            parts.append(f"Completed: {', '.join(self.memory.completed_steps[-5:])}")

        if self.memory.artifact_ids:
            parts.append(f"Artifacts: {len(self.memory.artifact_ids)} refs")

        if self.memory.recent_tool_digest:
            parts.append(f"Recent tools: {', '.join(self.memory.recent_tool_digest[-3:])}")

        if self.memory.recent_result_digest:
            parts.append("Recent results:\n" + "\n".join(self.memory.recent_result_digest[-3:]))

        # Surface open risks / rejection feedback so the model corrects course.
        if self.memory.open_risks:
            parts.append("Warnings:\n" + "\n".join(self.memory.open_risks[-3:]))

        parts.append(f"Available tools: {', '.join(visible_tool_names)}")

        return "\n".join(parts)


def _find_artifact_refs(value: object) -> list[str]:
    """Recursively collect artifact IDs from structured tool results."""
    refs: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"artifact_id", "result_artifact_id"} and isinstance(item, str) and item:
                refs.append(item)
            elif key in {"artifact_ids", "input_artifact_ids"} and isinstance(item, list):
                refs.extend(str(entry) for entry in item if entry)
            refs.extend(_find_artifact_refs(item))
    elif isinstance(value, list):
        for item in value:
            refs.extend(_find_artifact_refs(item))
    return refs
