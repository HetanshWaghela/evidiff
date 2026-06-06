"""Tool specification and registry for Evidiff."""

from __future__ import annotations

from enum import Enum
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field

from evidiff.runtime.errors import ToolNotFoundError


# --- Enums for ToolSpec fields ---


class AgentState(str, Enum):
    INIT = "init"
    DISCOVER_REPO = "discover_repo"
    RESEARCH_UPSTREAM = "research_upstream"
    EXTRACT_RULES = "extract_rules"
    MAP_IMPACT = "map_impact"
    PLAN_RECIPE = "plan_recipe"
    APPLY_PATCH = "apply_patch"
    VERIFY = "verify"
    REVIEW = "review"
    DOSSIER = "dossier"
    DONE = "done"
    BLOCKED_POLICY = "blocked_policy"
    BLOCKED_EVIDENCE = "blocked_evidence"
    BLOCKED_BUDGET = "blocked_budget"
    ANALYZE_FAILURE = "analyze_failure"


class SideEffect(str, Enum):
    NONE = "none"
    ARTIFACT_WRITE = "artifact_write"
    REPO_WRITE = "repo_write"
    NETWORK = "network"
    SHELL = "shell"
    SUBAGENT = "subagent"


class RiskLevel(str, Enum):
    READ = "read"
    WRITE = "write"
    EXEC = "exec"
    NETWORK = "network"
    DESTRUCTIVE = "destructive"


class Idempotency(str, Enum):
    IDEMPOTENT = "idempotent"
    RETRY_SAFE = "retry_safe"
    NON_IDEMPOTENT = "non_idempotent"


class ArtifactType(str, Enum):
    SOURCE_CARDS = "source_cards"
    MIGRATION_CLAIMS = "migration_claims"
    MIGRATION_RULES = "migration_rules"
    USAGE_MATCHES = "usage_matches"
    IMPACT_GRAPH = "impact_graph"
    PATCH_HUNK_PLANS = "patch_hunk_plans"
    MIGRATION_RECIPE = "migration_recipe"
    PATCH_APPLIED = "patch_applied"
    VERIFICATION_REPORT = "verification_report"
    REVIEW_FINDINGS = "review_findings"
    MIGRATION_DOSSIER = "migration_dossier"
    EVENTS = "events"
    REGISTRY_SNAPSHOT = "registry_snapshot"
    WORKING_MEMORY = "working_memory"
    RAW_SOURCE = "raw_source"


# --- RetryPolicy ---


class RetryPolicy(BaseModel):
    max_retries: int = 0
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 30.0
    retryable_error_types: list[str] = Field(default_factory=list)


# --- ToolSpec ---


class ToolSpec(BaseModel):
    """Specification for a single tool in the registry."""

    name: str
    namespace: str
    version: str = "1.0.0"
    description: str = ""
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    side_effect: SideEffect = SideEffect.NONE
    risk_level: RiskLevel = RiskLevel.READ
    idempotency: Idempotency = Idempotency.IDEMPOTENT
    policy_scopes: list[str] = Field(default_factory=list)
    timeout_seconds: int = 60
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)
    visible_in_states: list[AgentState] = Field(default_factory=list)
    output_artifact_types: list[ArtifactType] = Field(default_factory=list)
    composes_with: list[str] = Field(default_factory=list)
    support_tier: Literal["A", "B", "C"] = "A"
    supported: bool = True
    promotes_to: AgentState | None = None

    # The actual function to execute (not serialized)
    _impl: Callable[..., Any] | None = None

    model_config = ConfigDict(arbitrary_types_allowed=True)

    def with_impl(self, fn: Callable[..., Any]) -> ToolSpec:
        """Return a copy with an implementation function attached."""
        spec = self.model_copy(deep=True)
        spec._impl = fn
        return spec


# --- ToolRegistry ---


class ToolRegistry:
    """Registry of tools with duplicate detection and namespace grouping."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._namespaces: dict[str, list[str]] = {}

    def register(self, spec: ToolSpec) -> None:
        """Register a tool. Raises ValueError on duplicate name."""
        if spec.name in self._tools:
            raise ValueError(f"Duplicate tool name: {spec.name}")
        self._tools[spec.name] = spec
        self._namespaces.setdefault(spec.namespace, []).append(spec.name)

    def get(self, name: str) -> ToolSpec:
        """Get a tool by name. Raises ToolNotFoundError if missing.

        Tolerates alternate namespace separators the model sometimes emits in
        place of the canonical dot (e.g. the OpenAI-compatible provider form
        ``repo__git_diff`` or ``repo::git_diff``): these normalize to
        ``repo.git_diff`` rather than failing as an unknown tool.
        """
        if name not in self._tools:
            normalized = name.replace("::", ".").replace("__", ".")
            if normalized in self._tools:
                return self._tools[normalized]
            raise ToolNotFoundError(name)
        return self._tools[name]

    def has(self, name: str) -> bool:
        """Check if a tool exists."""
        return name in self._tools

    def all_names(self) -> list[str]:
        """Return all registered tool names sorted."""
        return sorted(self._tools.keys())

    def all_specs(self) -> list[ToolSpec]:
        """Return all registered tool specs."""
        return list(self._tools.values())

    def namespaces(self) -> dict[str, list[str]]:
        """Return namespace -> tool names mapping."""
        return dict(self._namespaces)

    def namespace_count(self) -> int:
        """Return number of distinct namespaces."""
        return len(self._namespaces)

    def tool_count(self) -> int:
        """Return total number of registered tools."""
        return len(self._tools)

    def visible_specs(self, tool_names: list[str]) -> list[ToolSpec]:
        """Return specs for tools whose names are in the given list."""
        return [self._tools[n] for n in tool_names if n in self._tools]

    def tools_for_state(self, state: AgentState) -> list[ToolSpec]:
        """Return tools visible in the given state."""
        return [s for s in self._tools.values() if state in s.visible_in_states]

    def to_openai_tools(self, tool_names: list[str] | None = None) -> list[dict[str, Any]]:
        """Export tool schemas in OpenAI function-calling format."""
        specs = (
            [self._tools[n] for n in tool_names if n in self._tools]
            if tool_names
            else list(self._tools.values())
        )
        return [
            {
                "type": "function",
                "function": {
                    "name": s.name,
                    "description": s.description,
                    "parameters": s.input_model.model_json_schema(),
                },
            }
            for s in specs
        ]

    def snapshot(self) -> dict[str, Any]:
        """Return a serializable snapshot of the registry."""
        return {
            "tool_count": self.tool_count(),
            "namespace_count": self.namespace_count(),
            "namespaces": self._namespaces,
            "tools": {
                name: {
                    "name": spec.name,
                    "namespace": spec.namespace,
                    "version": spec.version,
                    "description": spec.description,
                    "side_effect": spec.side_effect.value,
                    "risk_level": spec.risk_level.value,
                    "idempotency": spec.idempotency.value,
                    "support_tier": spec.support_tier,
                    "supported": spec.supported,
                    "composes_with": spec.composes_with,
                    "promotes_to": spec.promotes_to.value if spec.promotes_to else None,
                }
                for name, spec in self._tools.items()
            },
        }
