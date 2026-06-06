"""Agent runtime: core loop that executes model-selected tools by registry lookup."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, Field

from evidiff.runtime.errors import (
    EvidiffError,
    ToolNotFoundError,
)
from evidiff.runtime.events import (
    BaseEvent,
    ModelCallEvent,
    ModelResponseEvent,
    RunCompletedEvent,
    RunFailedEvent,
    RunStartedEvent,
    StateTransitionEvent,
    ToolCallEvent,
    ToolErrorEvent,
    ToolResultEvent,
)
from evidiff.runtime.model_client import AgentDecision, FinalResult, ModelClient
from evidiff.runtime.registry import AgentState, ToolRegistry, ToolSpec
from evidiff.runtime.state_machine import StateMachine


# --- Run Budget ---


class RunBudget(BaseModel):
    max_steps: int = 100
    remaining_steps: int = 100

    def consume(self) -> None:
        if self.remaining_steps <= 0:
            raise EvidiffError("Budget exhausted")
        self.remaining_steps -= 1


# --- Run State ---


class RunState(BaseModel):
    run_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    parent_run_id: str | None = None
    current_state: AgentState = AgentState.INIT
    goal: str = ""
    budget: RunBudget = Field(default_factory=RunBudget)
    done: bool = False
    terminal_result: FinalResult | None = None
    tool_call_count: int = 0
    subagent_count: int = 0
    state_sequence: list[str] = Field(default_factory=list)


# --- Tool Result ---


class ToolResult(BaseModel):
    """Structured result from a tool execution."""

    tool_name: str
    output: Any = None
    artifact_ids: list[str] = Field(default_factory=list)
    error: str | None = None

    def is_error(self) -> bool:
        return self.error is not None


# --- Reference resolver for composition ---


def resolve_references(args: dict[str, Any], tool_results: dict[str, Any]) -> dict[str, Any]:
    """Resolve $from_tool references in arguments.

    Supports:
    - {"$from_tool": "tool_name", "path": "output.field"} -> resolves from prior tool result
    """
    resolved = {}
    for key, value in args.items():
        if isinstance(value, dict) and "$from_tool" in value:
            tool_name = value["$from_tool"]
            path = value.get("path", "output")
            if tool_name in tool_results:
                result_data = tool_results[tool_name]
                # Navigate path
                current = result_data
                for part in path.split("."):
                    if isinstance(current, dict) and part in current:
                        current = current[part]
                    else:
                        current = None
                        break
                resolved[key] = current
            else:
                resolved[key] = value
        elif isinstance(value, dict):
            resolved[key] = resolve_references(value, tool_results)
        elif isinstance(value, list):
            resolved[key] = [
                resolve_references(item, tool_results) if isinstance(item, dict) else item
                for item in value
            ]
        else:
            resolved[key] = value
    return resolved


# --- AgentRuntime ---


class AgentRuntime:
    """Core agent runtime that executes model-selected tools by registry lookup.

    No hand-routed dispatch: tool choice is always a model-shaped decision
    resolved through the ToolRegistry.
    """

    def __init__(
        self,
        model_client: ModelClient,
        registry: ToolRegistry,
        goal: str = "",
        budget: RunBudget | None = None,
        executor: Any = None,
    ) -> None:
        self.model_client = model_client
        self.registry = registry
        self.state = RunState(goal=goal, budget=budget or RunBudget())
        self.events: list[BaseEvent] = []
        if executor is None:
            from evidiff.runtime.executor import Executor
            self.executor = Executor(registry)
        else:
            self.executor = executor
        self.state_machine = StateMachine()
        self._tool_results: dict[str, Any] = {}

    def _emit(self, event: BaseEvent) -> None:
        self.events.append(event)

    def _get_visible_tools(self) -> list[ToolSpec]:
        """Get tools visible in current state."""
        spec = self.state_machine.spec_for(self.state.current_state)
        if spec.visible_tool_names:
            return self.registry.visible_specs(spec.visible_tool_names)
        return self.registry.all_specs()

    def _advance_state(self, tool_name: str) -> None:
        """Advance state based on tool execution and gates."""
        # Map tool names to state progressions
        tool_state_map = {
            "dependency.read_manifest": AgentState.DISCOVER_REPO,
            "dependency.locate_dependency": AgentState.RESEARCH_UPSTREAM,
            "subagents.spawn_source_researcher": AgentState.RESEARCH_UPSTREAM,
            "research.extract_source_cards": AgentState.RESEARCH_UPSTREAM,
            "research.rank_sources": AgentState.EXTRACT_RULES,
            "migration.extract_rules": AgentState.EXTRACT_RULES,
            "migration.classify_breaking_changes": AgentState.MAP_IMPACT,
            "repo.search_text": AgentState.MAP_IMPACT,
            "symbols.find_imports": AgentState.MAP_IMPACT,
            "symbols.find_call_sites": AgentState.MAP_IMPACT,
            "migration.build_impact_graph": AgentState.MAP_IMPACT,
            "tests.detect_commands": AgentState.PLAN_RECIPE,
            "migration.generate_recipe": AgentState.PLAN_RECIPE,
            "migration.validate_recipe": AgentState.APPLY_PATCH,
            "migration.apply_recipe": AgentState.VERIFY,
            "migration.apply_patch": AgentState.VERIFY,
            "tests.select_impacted_tests": AgentState.VERIFY,
            "tests.run_unit_tests": AgentState.VERIFY,
            "tests.analyze_failures": AgentState.REVIEW,
            "repo.git_diff": AgentState.REVIEW,
            "migration.review_patch_links": AgentState.REVIEW,
            "subagents.spawn_migration_reviewer": AgentState.DOSSIER,
            "report.write_evidence_graph": AgentState.DOSSIER,
            "report.write_pr_dossier": AgentState.DOSSIER,
        }

        target_state = tool_state_map.get(tool_name)
        if target_state and target_state != self.state.current_state:
            # Try to advance
            legal = self.state_machine.legal_transitions(self.state.current_state)
            if target_state in legal:
                old_state = self.state.current_state
                self.state.current_state = target_state
                self.state.state_sequence.append(target_state.value)
                self._emit(
                    StateTransitionEvent(
                        run_id=self.state.run_id,
                        from_state=old_state.value,
                        to_state=target_state.value,
                        gate_passed=True,
                    )
                )

    async def execute_tool(self, decision: AgentDecision) -> ToolResult:
        """Execute a single tool by registry lookup. No dispatch routing."""
        if not decision.is_tool_call():
            return ToolResult(tool_name="", error="Decision is not a tool call")

        tool_name = decision.tool_name

        try:
            self.registry.get(tool_name)
        except ToolNotFoundError as e:
            return ToolResult(tool_name=tool_name, error=str(e))

        # Resolve $from_tool references
        resolved_args = resolve_references(decision.arguments, self._tool_results)

        visible_names = [spec.name for spec in self._get_visible_tools()]
        result = await self.executor.execute(
            tool_name,
            resolved_args,
            visible_tools=visible_names,
        )
        if not result.is_error():
            output_dict = result.output.model_dump() if hasattr(result.output, "model_dump") else result.output
            self._tool_results[tool_name] = {"output": output_dict}
        return result

    async def run(self) -> RunState:
        """Execute the core agent loop."""
        self._emit(
            RunStartedEvent(
                run_id=self.state.run_id,
                goal=self.state.goal,
                budget_steps=self.state.budget.max_steps,
            )
        )
        self.state.state_sequence = [self.state.current_state.value]

        try:
            while not self.state.done and self.state.budget.remaining_steps > 0:
                self.state.budget.consume()

                # Build visible tools from state machine
                visible = self._get_visible_tools()
                visible_names = [s.name for s in visible]

                # Emit model call event
                model_call_event = ModelCallEvent(
                    run_id=self.state.run_id,
                    visible_tool_names=visible_names,
                )
                self._emit(model_call_event)

                # Get model decision
                decision = await self.model_client.next_action(
                    prompt=f"Goal: {self.state.goal}",
                    tools=visible,
                )

                # Emit model response event
                self._emit(
                    ModelResponseEvent(
                        run_id=self.state.run_id,
                        decision=decision.model_dump(),
                    )
                )

                # If model says we're done
                if decision.is_final():
                    self.state.done = True
                    self.state.terminal_result = decision.final
                    break

                # Emit tool call event
                tool_call_event = ToolCallEvent(
                    tool_name=decision.tool_name or "",
                    arguments=decision.arguments,
                    run_id=self.state.run_id,
                    decision_event_id=model_call_event.event_id,
                )
                self._emit(tool_call_event)

                # Execute tool by registry lookup
                result = await self.execute_tool(decision)
                self.state.tool_call_count += 1

                # Emit result or error
                if result.is_error():
                    self._emit(
                        ToolErrorEvent(
                            tool_name=result.tool_name,
                            error_type="ToolExecutionError",
                            error_message=result.error or "",
                            run_id=self.state.run_id,
                            tool_call_event_id=tool_call_event.event_id,
                        )
                    )
                else:
                    output_dict = (
                        result.output.model_dump()
                        if hasattr(result.output, "model_dump")
                        else result.output
                    )
                    self._emit(
                        ToolResultEvent(
                            tool_name=result.tool_name,
                            result={"output": output_dict},
                            run_id=self.state.run_id,
                            tool_call_event_id=tool_call_event.event_id,
                        )
                    )
                    # Track subagent calls
                    if result.tool_name.startswith("subagents.spawn"):
                        self.state.subagent_count += 1

                    # Advance state based on successful tool execution
                    self._advance_state(decision.tool_name)

            if self.state.done and self.state.current_state == AgentState.DOSSIER:
                old_state = self.state.current_state
                self.state.current_state = AgentState.DONE
                self.state.state_sequence.append(AgentState.DONE.value)
                self._emit(
                    StateTransitionEvent(
                        run_id=self.state.run_id,
                        from_state=old_state.value,
                        to_state=AgentState.DONE.value,
                        gate_passed=True,
                    )
                )

            if not self.state.done:
                self.state.done = True
                self.state.terminal_result = FinalResult(
                    summary="Budget exhausted or loop ended", status="budget_exceeded"
                )

        except Exception as e:
            self.state.done = True
            self.state.terminal_result = FinalResult(summary=str(e), status="failed")
            self._emit(
                RunFailedEvent(
                    error_type=type(e).__name__,
                    error_message=str(e),
                    run_id=self.state.run_id,
                )
            )

        self._emit(
            RunCompletedEvent(
                final_status=self.state.terminal_result.status if self.state.terminal_result else "unknown",
                tool_call_count=self.state.tool_call_count,
                subagent_count=self.state.subagent_count,
                run_id=self.state.run_id,
            )
        )

        return self.state
