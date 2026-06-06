"""Agent runtime: core loop that executes model-selected tools by registry lookup."""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.runtime.errors import (
    EvidiffError,
    ModelOutputError,
    RateLimitExceededError,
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
from evidiff.runtime.context import ContextManager, WorkingMemory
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


def _is_ref(value: Any) -> bool:
    return isinstance(value, dict) and "$from_tool" in value


def _coerce_ref(value: Any) -> Any:
    """Return a ref dict if ``value`` is one, including a JSON-encoded ref string.

    Weaker models sometimes emit the reference as a *string* —
    ``'{"$from_tool": "t", "path": "output.x"}'`` — instead of a JSON object. Left
    as-is it bypasses ref resolution and leaks verbatim into a tool argument (e.g.
    as a shell command, tripping policy). Parse such strings back into ref dicts.
    """
    if _is_ref(value):
        return value
    if isinstance(value, str):
        s = value.strip()
        if s.startswith("{") and "$from_tool" in s:
            try:
                parsed = json.loads(s)
            except (json.JSONDecodeError, ValueError):
                return None
            if _is_ref(parsed):
                return parsed
    return None


def _resolve_ref(ref: dict[str, Any], tool_results: dict[str, Any]) -> Any:
    """Resolve a single {"$from_tool", "path"} reference to its value.

    Path segments support both dict keys and array indexing, e.g.
    ``output.commands[0].command`` — models routinely index into list-typed
    outputs. An unresolvable reference (source tool not run yet, or path miss)
    yields None so the caller can drop it and fall back to the field default,
    rather than leaking a raw ``{"$from_tool": ...}`` dict into a tool argument.
    """
    tool_name = ref["$from_tool"]
    path = ref.get("path", "output")
    if tool_name not in tool_results:
        return None  # source tool hasn't produced output; let arg fall back
    current = tool_results[tool_name]
    for part in path.split("."):
        # Split a segment like "commands[0]" into key "commands" + index 0.
        key, _, idx = part.partition("[")
        if key:
            if isinstance(current, dict) and key in current:
                current = current[key]
            else:
                return None
        if idx:  # had a [N] suffix
            try:
                i = int(idx.rstrip("]"))
                current = current[i]
            except (ValueError, IndexError, TypeError, KeyError):
                return None
    return current


def resolve_references(args: dict[str, Any], tool_results: dict[str, Any]) -> dict[str, Any]:
    """Resolve $from_tool references in arguments.

    Supports:
    - {"$from_tool": "tool_name", "path": "output.field"} as a value
    - a JSON-encoded ref *string* (some models stringify the object)
    - the same reference wrapped in a list, e.g. [{"$from_tool": ...}] — models
      frequently do this for list-typed arguments. A reference inside a list is
      resolved, and if it resolves to a list its items are spliced in (so
      [{ref->[r1,r2]}] becomes [r1, r2], not [[r1, r2]]).
    """
    resolved = {}
    for key, value in args.items():
        ref = _coerce_ref(value)
        if ref is not None:
            resolved[key] = _resolve_ref(ref, tool_results)
        elif isinstance(value, dict):
            resolved[key] = resolve_references(value, tool_results)
        elif isinstance(value, list):
            new_list: list[Any] = []
            for item in value:
                item_ref = _coerce_ref(item)
                if item_ref is not None:
                    resolved_item = _resolve_ref(item_ref, tool_results)
                    if isinstance(resolved_item, list):
                        new_list.extend(resolved_item)
                    else:
                        new_list.append(resolved_item)
                elif isinstance(item, dict):
                    new_list.append(resolve_references(item, tool_results))
                else:
                    new_list.append(item)
            resolved[key] = new_list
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
        context_manager: ContextManager | None = None,
        event_sink: Any = None,
    ) -> None:
        self.model_client = model_client
        self.registry = registry
        # Optional callback invoked with each event as it is emitted, so the
        # JSONL ledger can be streamed to disk incrementally: a run killed
        # mid-flight still leaves its partial ledger and viewers can follow live.
        self._event_sink = event_sink
        self.state = RunState(goal=goal, budget=budget or RunBudget())
        self.events: list[BaseEvent] = []
        # Steps taken in the current phase without advancing (for stall forcing).
        self._steps_in_state = 0
        # Isolated workspace created by repo.prepare_workspace; once known, all
        # repo operations are pinned to it so the model can't read/patch outside
        # the sandbox (and policy write-isolation holds even if it passes the
        # original source path).
        self._workspace_root: str | None = None
        if executor is None:
            from evidiff.runtime.executor import Executor
            self.executor = Executor(registry)
        else:
            self.executor = executor
        self.state_machine = StateMachine()
        self._tool_results: dict[str, Any] = {}
        self.context_manager = context_manager
        self.working_memory = (
            context_manager.memory if context_manager else WorkingMemory(goal=goal)
        )

    def _emit(self, event: BaseEvent) -> None:
        self.events.append(event)
        if self._event_sink is not None:
            try:
                self._event_sink(event)
            except Exception:
                # Never let ledger streaming break the run.
                pass

    def _get_visible_tools(self) -> list[ToolSpec]:
        """Get tools visible in current state."""
        spec = self.state_machine.spec_for(self.state.current_state)
        if spec.visible_tool_names:
            return self.registry.visible_specs(spec.visible_tool_names)
        return self.registry.all_specs()

    def _advance_state(self, tool_name: str, output: dict[str, Any]) -> None:
        """Advance state based on tool execution and gates."""
        target_state = self.registry.get(tool_name).promotes_to
        if target_state and target_state != self.state.current_state:
            if not self._semantic_gate_passed(tool_name, output):
                return
            # Try to advance
            legal = self.state_machine.legal_transitions(self.state.current_state)
            if target_state in legal:
                old_state = self.state.current_state
                self.state.current_state = target_state
                self.state.state_sequence.append(target_state.value)
                self._steps_in_state = 0
                self._emit(
                    StateTransitionEvent(
                        run_id=self.state.run_id,
                        from_state=old_state.value,
                        to_state=target_state.value,
                        gate_passed=True,
                    )
                )

    def _semantic_gate_passed(self, tool_name: str, output: dict[str, Any]) -> bool:
        """Require meaningful tool output before state promotion."""
        predicates = {
            "repo.prepare_workspace": lambda: output.get("prepared") is True,
            "dependency.locate_dependency": lambda: output.get("found") is True,
            "research.rank_sources": lambda: bool(output.get("accepted")),
            "research.extract_claims": lambda: bool(output.get("claims")),
            "migration.extract_rules": lambda: output.get("total_extracted", 0) > 0,
            "migration.build_impact_graph": lambda: bool(output.get("impact_graph")),
            "tests.detect_commands": lambda: bool(output.get("commands")),
            "migration.generate_recipe": lambda: output.get("hunk_count", 0) > 0,
            "migration.validate_recipe": lambda: (
                output.get("valid") is True and bool(output.get("validation_token"))
            ),
            "migration.apply_recipe": lambda: output.get("applied") is True,
            "migration.apply_patch": lambda: False,
            "tests.build_verification_report": lambda: bool(output.get("verification_report")),
            "subagents.spawn_migration_reviewer": lambda: (
                output.get("status") == "completed"
                and (output.get("review_verdict") or {}).get("recommendation") == "accept"
            ),
            "report.write_pr_dossier": lambda: output.get("written") is True,
        }
        predicate = predicates.get(tool_name)
        return predicate() if predicate else True

    # Per-state guidance aligned with the state machine: each phase lists the
    # prerequisite tools then the ONE tool that advances to the next phase.
    # Do not repeat already-completed steps (see "Completed" in the prompt).
    _STATE_GUIDANCE: dict[str, str] = {
        "init": (
            "Call repo.prepare_workspace with source_repo = the exact repo path in the goal, "
            "workspace_root under artifacts/runs/, and dependency_name = the library being "
            "migrated (e.g. 'pydantic'). This advances to discover_repo."
        ),
        "discover_repo": (
            "Call dependency.read_manifest, then dependency.locate_dependency (dep_name = the "
            "library, repo_root = the workspace_root from repo.prepare_workspace). "
            "dependency.locate_dependency advances to research_upstream. Do not re-explore."
        ),
        "research_upstream": (
            "Call research.extract_source_cards with corpus_dir = the exact corpus_dir path "
            "named in the goal (the upstream migration sources — NOT the repository/workspace "
            "path). Then call research.rank_sources on its source_cards (use a $from_tool "
            "reference). research.rank_sources advances to extract_rules. "
            "Do NOT call extract_source_cards more than once and never point it at the repo."
        ),
        "extract_rules": (
            "Using the accepted sources, call research.extract_claims, then "
            "migration.extract_rules (claims), then migration.classify_breaking_changes (rules). "
            "migration.classify_breaking_changes advances to map_impact. "
            "Do NOT call research.extract_source_cards again — research is already done."
        ),
        "map_impact": (
            "Call migration.build_impact_graph (rules + repo_root), then tests.detect_commands "
            "(repo_root). tests.detect_commands advances to plan_recipe."
        ),
        "plan_recipe": (
            "Call migration.generate_recipe (rules, claims, impact_graph, repo_root, "
            "dependency_name), then migration.validate_recipe. validate_recipe advances to "
            "apply_patch."
        ),
        "apply_patch": (
            "Call migration.apply_recipe (recipe, repo_root, validation_token from "
            "validate_recipe). This advances to verify."
        ),
        "verify": (
            "Call tests.run_unit_tests (command from detect_commands, repo_root, environment "
            "PYTHONPATH='.evidiff_support:.'), then tests.build_verification_report, then "
            "tests.analyze_failures. tests.analyze_failures advances to review."
        ),
        "review": (
            "Call report.build_evidence_graph, then subagents.spawn_migration_reviewer (passing "
            "recipe, evidence_graph, applied_hunks, verification_report). "
            "spawn_migration_reviewer advances to dossier."
        ),
        "dossier": (
            "Call report.write_pr_dossier with the accepted/rejected sources, rules, recipe, "
            "applied_hunks, evidence_graph, verification_report and review_verdict. Once it "
            "returns written=true, STOP and return a final result (status completed)."
        ),
    }

    # Ordered tools that must run to complete each phase (prerequisites first,
    # then the tool that advances to the next phase). Progress guardrail: when
    # the model stalls, the runtime narrows visibility to the FIRST not-yet-
    # completed required tool, so prerequisites can't be skipped (e.g. the model
    # must build the impact graph before leaving map_impact).
    _STATE_REQUIRED_TOOLS: dict[str, list[str]] = {
        "init": ["repo.prepare_workspace"],
        "discover_repo": ["dependency.read_manifest", "dependency.locate_dependency"],
        "research_upstream": ["research.extract_source_cards", "research.rank_sources"],
        "extract_rules": [
            "research.extract_claims",
            "migration.extract_rules",
            "migration.classify_breaking_changes",
        ],
        "map_impact": ["migration.build_impact_graph", "tests.detect_commands"],
        "plan_recipe": ["migration.generate_recipe", "migration.validate_recipe"],
        "apply_patch": ["migration.apply_recipe"],
        "verify": [
            "tests.run_unit_tests",
            "tests.build_verification_report",
            "tests.analyze_failures",
        ],
        "review": ["report.build_evidence_graph", "subagents.spawn_migration_reviewer"],
        "dossier": ["report.build_evidence_graph", "report.write_pr_dossier"],
    }
    # Force the advancing tool once the model has taken this many non-advancing
    # steps in the current phase (giving it room to run prerequisites first).
    _STALL_THRESHOLD = 2

    def _build_model_prompt(self, visible_names: list[str]) -> str:
        self.working_memory.active_phase = self.state.current_state.value
        if self.context_manager:
            prompt = self.context_manager.build_prompt(self.state.goal, visible_names)
        else:
            prompt = f"Goal: {self.state.goal}\nAvailable tools: {', '.join(visible_names)}"
        state_hint = self._STATE_GUIDANCE.get(self.state.current_state.value, "")
        completed = self.working_memory.completed_steps
        # Lead with the required next action so weak models do not wander; remind
        # them not to repeat tools already completed this phase.
        directive = ""
        if state_hint:
            directive = f"REQUIRED NEXT ACTION ({self.state.current_state.value}): {state_hint}\n"
            if completed:
                directive += (
                    "Already completed (do NOT call these again): "
                    f"{', '.join(dict.fromkeys(completed))}\n"
                )
        return (
            f"{directive}{prompt}\nCurrent state: {self.state.current_state.value}\n"
            "Choose exactly the next tool named in the REQUIRED NEXT ACTION above. "
            "Use prior structured results; "
            "do not invent artifact IDs or claim success without proof. "
            "When a tool needs a repository path, use the exact repository path named in "
            "the goal as source_repo (never a parent directory of it); set workspace_root "
            "to a fresh path under artifacts/runs/.\n"
            "To pass a structured result from a PRIOR tool into an argument, DO NOT retype "
            "it; instead set that argument to a reference object of the form "
            '{"$from_tool": "<prior_tool_name>", "path": "output.<field>"}. '
            'For example, to feed ranked sources into research.extract_claims, pass '
            'source_cards = {"$from_tool": "research.rank_sources", "path": "output.accepted"}. '
            "Always use these references for list/dict arguments like source_cards, claims, "
            "rules, recipe, impact_graph, verification_report, and evidence_graph."
        )

    def _can_accept_final(self, final: FinalResult) -> bool:
        """Only proof-bearing runtimes require the dossier terminal gate."""
        if final.status in {"blocked", "failed", "budget_exceeded", "unproven"}:
            return True
        if not self.registry.has("report.write_pr_dossier"):
            return True
        dossier_output = self._tool_results.get("report.write_pr_dossier", {}).get(
            "output", {}
        )
        return (
            self.state.current_state == AgentState.DOSSIER
            and isinstance(dossier_output, dict)
            and dossier_output.get("written") is True
        )

    def _policy_artifact_root(self) -> str | None:
        """The run's artifact root from the executor policy, if available."""
        try:
            return self.executor.config.policy.artifact_root
        except AttributeError:
            return None

    def _tool_output(self, tool_name: str) -> Any:
        """Return the whole output dict of a prior tool result, or None."""
        return self._tool_results.get(tool_name, {}).get("output")

    def _tool_output_field(self, tool_name: str, field: str) -> Any:
        """Return output.<field> from a prior tool result (dotted paths ok)."""
        current: Any = self._tool_results.get(tool_name, {}).get("output", {})
        for part in field.split("."):
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return None
        return current

    # Known composition points: which prior tool output feeds each structured
    # argument. field=None means the whole output of the source tool.
    _TOOL_INPUT_COMPOSITION: dict[str, dict[str, tuple[str, str | None]]] = {
        "research.rank_sources": {
            "source_cards": ("research.extract_source_cards", "source_cards"),
        },
        "research.extract_claims": {
            "source_cards": ("research.rank_sources", "accepted"),
        },
        "migration.extract_rules": {
            "claims": ("research.extract_claims", "claims"),
        },
        "migration.classify_breaking_changes": {
            "rules": ("migration.extract_rules", "rules"),
        },
        "migration.build_impact_graph": {
            "rules": ("migration.extract_rules", "rules"),
        },
        "migration.generate_recipe": {
            "rules": ("migration.extract_rules", "rules"),
            "claims": ("research.extract_claims", "claims"),
            "impact_graph": ("migration.build_impact_graph", "impact_graph"),
        },
        "migration.validate_recipe": {
            "recipe": ("migration.generate_recipe", "recipe"),
            "rules": ("migration.extract_rules", "rules"),
            "claims": ("research.extract_claims", "claims"),
            "source_cards": ("research.rank_sources", "accepted"),
            "impact_graph": ("migration.build_impact_graph", "impact_graph"),
        },
        "migration.apply_recipe": {
            "recipe": ("migration.generate_recipe", "recipe"),
            "validation_token": ("migration.validate_recipe", "validation_token"),
        },
        "tests.build_verification_report": {
            "command_result": ("tests.run_unit_tests", None),
            "applied_hunks": ("migration.apply_recipe", "applied_hunks"),
        },
        "report.build_evidence_graph": {
            "source_cards": ("research.rank_sources", "accepted"),
            "claims": ("research.extract_claims", "claims"),
            "rules": ("migration.extract_rules", "rules"),
            "impact_graph": ("migration.build_impact_graph", "impact_graph"),
            "recipe": ("migration.generate_recipe", "recipe"),
            "applied_hunks": ("migration.apply_recipe", "applied_hunks"),
            "verification_report": ("tests.build_verification_report", "verification_report"),
        },
        "migration.review_patch_links": {
            "recipe": ("migration.generate_recipe", "recipe"),
            "evidence_graph": ("report.build_evidence_graph", "evidence_graph"),
            "applied_hunks": ("migration.apply_recipe", "applied_hunks"),
            "verification_report": ("tests.build_verification_report", "verification_report"),
        },
        "subagents.spawn_migration_reviewer": {
            "recipe": ("migration.generate_recipe", "recipe"),
            "evidence_graph": ("report.build_evidence_graph", "evidence_graph"),
            "applied_hunks": ("migration.apply_recipe", "applied_hunks"),
            "verification_report": ("tests.build_verification_report", "verification_report"),
        },
        "report.write_pr_dossier": {
            "accepted_sources": ("research.rank_sources", "accepted"),
            "rejected_sources": ("research.rank_sources", "rejected"),
            "claims": ("research.extract_claims", "claims"),
            "migration_rules": ("migration.extract_rules", "rules"),
            "impact_graph": ("migration.build_impact_graph", "impact_graph"),
            "recipe": ("migration.generate_recipe", "recipe"),
            "applied_hunks": ("migration.apply_recipe", "applied_hunks"),
            "evidence_graph": ("report.build_evidence_graph", "evidence_graph"),
            "verification_report": ("tests.build_verification_report", "verification_report"),
            "review_verdict": ("subagents.spawn_migration_reviewer", "review_verdict"),
            "review_child_run_id": ("subagents.spawn_migration_reviewer", "child_run_id"),
            "review_result_artifact_id": (
                "subagents.spawn_migration_reviewer",
                "envelope.result_artifact_id",
            ),
        },
        "report.write_evidence_graph": {
            "evidence_graph": ("report.build_evidence_graph", "evidence_graph"),
        },
    }

    async def execute_tool(self, decision: AgentDecision) -> ToolResult:
        """Execute a single tool by registry lookup. No dispatch routing."""
        if not decision.is_tool_call():
            return ToolResult(tool_name="", error="Decision is not a tool call")

        tool_name = decision.tool_name

        try:
            # Canonicalize the name (the registry tolerates ``::``/``__``
            # separators) so all downstream keying — _tool_results, composition,
            # state advancement — uses the dotted form.
            tool_name = self.registry.get(tool_name).name
        except ToolNotFoundError as e:
            return ToolResult(tool_name=tool_name, error=str(e))

        # Resolve $from_tool references
        resolved_args = resolve_references(decision.arguments, self._tool_results)

        # Drop top-level None-valued arguments so that a model emitting
        # `field: null` falls back to the field's default (e.g. an empty list)
        # instead of triggering a pydantic non-nullable validation error.
        # Also drop any argument that is still an unresolved $from_tool reference
        # (e.g. the source tool never ran): leaking the raw ref dict into a tool
        # arg trips policy/validation, so fall back to the field default instead.
        resolved_args = {
            k: v
            for k, v in resolved_args.items()
            if v is not None and _coerce_ref(v) is None
        }

        # Pin prepare_workspace to create the sandbox INSIDE this run's artifact
        # root, so it matches the policy's write-isolation boundary (the model
        # otherwise picks an arbitrary artifacts/runs/* path that policy denies).
        if tool_name == "repo.prepare_workspace":
            art = self._policy_artifact_root()
            if art:
                resolved_args["workspace_root"] = str(Path(art) / "workspace" / "repo")
        # Pin every other repo operation to the isolated workspace once it exists,
        # so the model can't operate on (or be denied for writing to) the
        # original source tree.
        elif self._workspace_root and "repo_root" in resolved_args:
            resolved_args["repo_root"] = self._workspace_root

        # Pin report writers to this run's artifact dir so the dossier and
        # evidence graph land where the viewer/eval expect them (the model
        # otherwise writes to the repo root or omits output_path).
        _report_paths = {
            "report.write_pr_dossier": "migration_dossier.md",
            "report.write_evidence_graph": "evidence_graph.json",
        }
        if tool_name in _report_paths:
            art = self._policy_artifact_root()
            if art:
                resolved_args["output_path"] = str(Path(art) / _report_paths[tool_name])

        # Compose multi-reference inputs from verified prior tool outputs rather
        # than trusting the model to thread many $from_tool references perfectly.
        # The model still owns which tool to call and when; the runtime owns the
        # data plumbing at these known composition points so the evidence chain
        # stays intact. (field=None means "the whole output of the source tool".)
        composition = self._TOOL_INPUT_COMPOSITION.get(tool_name)
        if composition:
            for key, (src_tool, field) in composition.items():
                canonical = (
                    self._tool_output(src_tool)
                    if field is None
                    else self._tool_output_field(src_tool, field)
                )
                if canonical is not None:
                    resolved_args[key] = canonical

        visible_names = [spec.name for spec in self._get_visible_tools()]
        result = await self.executor.execute(
            tool_name,
            resolved_args,
            visible_tools=visible_names,
        )
        if not result.is_error():
            output_dict = result.output.model_dump() if hasattr(result.output, "model_dump") else result.output
            self._tool_results[tool_name] = {"output": output_dict}
            if tool_name == "repo.prepare_workspace" and isinstance(output_dict, dict):
                ws = output_dict.get("workspace_root")
                if ws:
                    self._workspace_root = ws
        return result

    async def run(self) -> RunState:
        """Execute the core agent loop."""
        self._emit(
            RunStartedEvent(
                run_id=self.state.run_id,
                goal=self.state.goal,
                budget_steps=self.state.budget.max_steps,
                mode=getattr(self.model_client, "mode", ""),
            )
        )
        self.state.state_sequence = [self.state.current_state.value]

        # Propagate run_id to executor for span attributes
        if hasattr(self.executor, "set_run_id"):
            self.executor.set_run_id(self.state.run_id)

        try:
            while not self.state.done and self.state.budget.remaining_steps > 0:
                self.state.budget.consume()

                # Build visible tools from state machine
                visible = self._get_visible_tools()
                visible_names = [s.name for s in visible]

                # Progress guardrail: if the model has stalled in this phase,
                # narrow the visible tools to just the one that advances to the
                # next phase. With a single tool and tool_choice="auto" the model
                # must call it (and still picks the arguments) — this works with
                # thinking models that reject a forced tool_choice.
                self._steps_in_state += 1
                if self._steps_in_state > self._STALL_THRESHOLD:
                    required = self._STATE_REQUIRED_TOOLS.get(
                        self.state.current_state.value, []
                    )
                    completed = set(self.working_memory.completed_steps)
                    # Force the first required tool not yet completed (and visible),
                    # so prerequisites run in order before the phase advances.
                    candidate = next(
                        (
                            t for t in required
                            if t not in completed and t in visible_names
                        ),
                        None,
                    )
                    if candidate:
                        visible = [s for s in visible if s.name == candidate]
                        visible_names = [candidate]

                # Emit model call event
                model_call_event = ModelCallEvent(
                    run_id=self.state.run_id,
                    visible_tool_names=visible_names,
                )
                self._emit(model_call_event)

                # Get model decision — handle transient rate limits with a
                # bounded wait-and-retry so the run isn't failed on a 429 that
                # Groq will clear in a few seconds.
                _rl_retries = 0
                _rl_max = 3
                _mo_retries = 0
                _mo_max = 3
                while True:
                    try:
                        if self.executor.tracer:
                            with self.executor.tracer.start_span(
                                "model.next_action",
                                {
                                    "run.id": self.state.run_id,
                                    "state": self.state.current_state.value,
                                    "visible_tool_count": len(visible),
                                },
                            ):
                                decision = await self.model_client.next_action(
                                    prompt=self._build_model_prompt(visible_names),
                                    tools=visible,
                                )
                        else:
                            decision = await self.model_client.next_action(
                                prompt=self._build_model_prompt(visible_names),
                                tools=visible,
                            )
                        break  # success
                    except RateLimitExceededError as rl_err:
                        if _rl_retries >= _rl_max:
                            raise
                        wait = rl_err.retry_after if rl_err.retry_after else 15.0
                        # Cap wait to avoid indefinite blocking inside a test run
                        wait = min(wait, 60.0)
                        _rl_retries += 1
                        await asyncio.sleep(wait)
                    except ModelOutputError:
                        # A transient provider/transport blip should not abort a
                        # long run; retry the step a bounded number of times.
                        if _mo_retries >= _mo_max:
                            raise
                        _mo_retries += 1
                        await asyncio.sleep(min(1.5 * _mo_retries, 8.0))

                # Emit model response event
                self._emit(
                    ModelResponseEvent(
                        run_id=self.state.run_id,
                        decision=decision.model_dump(),
                    )
                )

                # If model says we're done
                if decision.is_final():
                    if decision.final and self._can_accept_final(decision.final):
                        self.state.done = True
                        self.state.terminal_result = decision.final
                        break
                    self.working_memory.open_risks.append(
                        f"Premature completion rejected in state {self.state.current_state.value}"
                    )
                    continue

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
                    # Feed the rejection back into working memory so the model
                    # sees what went wrong and picks a valid tool next iteration.
                    self.working_memory.open_risks.append(
                        f"Tool '{result.tool_name}' rejected: {result.error}. "
                        f"Available tools: {', '.join([s.name for s in self._get_visible_tools()])}"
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
                    if (
                        result.tool_name.startswith("subagents.spawn")
                        and isinstance(output_dict, dict)
                        and output_dict.get("status") == "completed"
                        and output_dict.get("child_run_id")
                    ):
                        self.state.subagent_count += 1

                    digest = json.dumps(output_dict, default=str, sort_keys=True)
                    self.working_memory.add_completed_step(result.tool_name)
                    self.working_memory.add_tool_digest(result.tool_name)
                    for artifact_id in result.artifact_ids:
                        self.working_memory.add_artifact_ref(artifact_id)
                    self.working_memory.add_result_digest(
                        f"{result.tool_name}: {digest[:1200]}"
                    )
                    # Advance state based on successful tool execution
                    self._advance_state(decision.tool_name, output_dict)

                    # Auto-finalize: once the dossier is written in the DOSSIER
                    # phase, the proof gate is satisfied — complete the run rather
                    # than relying on the model to emit a final result (it tends
                    # to keep calling report tools otherwise).
                    if (
                        decision.tool_name == "report.write_pr_dossier"
                        and self.state.current_state == AgentState.DOSSIER
                        and isinstance(output_dict, dict)
                        and output_dict.get("written") is True
                    ):
                        status = (
                            "completed"
                            if output_dict.get("risk_category") == "proven"
                            else "unproven"
                        )
                        self.state.done = True
                        self.state.terminal_result = FinalResult(
                            summary=(
                                "Migration dossier written; "
                                f"risk_category={output_dict.get('risk_category')}"
                            ),
                            status=status,
                        )
                        break

                if self.context_manager and self.context_manager.should_compact(self.events):
                    if self.executor.tracer:
                        with self.executor.tracer.start_span(
                            "context.compact", {"run.id": self.state.run_id}
                        ):
                            compaction = self.context_manager.compact(
                                self.events, self.state.run_id
                            )
                    else:
                        compaction = self.context_manager.compact(
                            self.events, self.state.run_id
                        )
                    self._emit(compaction)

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
