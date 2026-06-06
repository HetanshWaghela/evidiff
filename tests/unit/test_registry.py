"""Tests for ToolSpec and ToolRegistry."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from evidiff.runtime.errors import ToolNotFoundError
from evidiff.runtime.registry import (
    AgentState,
    ArtifactType,
    Idempotency,
    RetryPolicy,
    RiskLevel,
    SideEffect,
    ToolRegistry,
    ToolSpec,
)


# --- Test input/output models ---


class EchoInput(BaseModel):
    message: str


class EchoOutput(BaseModel):
    echo: str


class NoopInput(BaseModel):
    pass


class NoopOutput(BaseModel):
    ok: bool = True


# --- Helpers ---


def _make_tool(name: str, namespace: str = "test") -> ToolSpec:
    return ToolSpec(
        name=name,
        namespace=namespace,
        description=f"Test tool {name}",
        input_model=EchoInput,
        output_model=EchoOutput,
    )


def _make_noop(name: str, namespace: str = "test") -> ToolSpec:
    return ToolSpec(
        name=name,
        namespace=namespace,
        description=f"Noop tool {name}",
        input_model=NoopInput,
        output_model=NoopOutput,
    )


# --- ToolSpec field tests ---


class TestToolSpec:
    def test_tool_spec_has_all_required_fields(self) -> None:
        spec = ToolSpec(
            name="test.tool",
            namespace="test",
            input_model=EchoInput,
            output_model=EchoOutput,
            side_effect=SideEffect.NONE,
            risk_level=RiskLevel.READ,
            idempotency=Idempotency.IDEMPOTENT,
            policy_scopes=["read"],
            timeout_seconds=30,
            retry_policy=RetryPolicy(max_retries=3),
            visible_in_states=[AgentState.INIT],
            output_artifact_types=[ArtifactType.SOURCE_CARDS],
            composes_with=["other.tool"],
        )
        assert spec.name == "test.tool"
        assert spec.namespace == "test"
        assert spec.side_effect == SideEffect.NONE
        assert spec.risk_level == RiskLevel.READ
        assert spec.idempotency == Idempotency.IDEMPOTENT
        assert spec.policy_scopes == ["read"]
        assert spec.timeout_seconds == 30
        assert spec.retry_policy.max_retries == 3
        assert AgentState.INIT in spec.visible_in_states
        assert ArtifactType.SOURCE_CARDS in spec.output_artifact_types
        assert "other.tool" in spec.composes_with

    def test_tool_spec_defaults(self) -> None:
        spec = ToolSpec(
            name="x",
            namespace="y",
            input_model=NoopInput,
            output_model=NoopOutput,
        )
        assert spec.version == "1.0.0"
        assert spec.side_effect == SideEffect.NONE
        assert spec.risk_level == RiskLevel.READ
        assert spec.idempotency == Idempotency.IDEMPOTENT
        assert spec.timeout_seconds == 60
        assert spec.policy_scopes == []
        assert spec.visible_in_states == []
        assert spec.output_artifact_types == []
        assert spec.composes_with == []
        assert spec.support_tier == "A"
        assert spec.supported is True
        assert spec.promotes_to is None

    def test_with_impl_returns_new_spec(self) -> None:
        spec = _make_tool("t1")

        def noop_fn(args):
            return None

        spec2 = spec.with_impl(noop_fn)
        assert spec2._impl is noop_fn
        assert spec._impl is None  # original unchanged


# --- ToolRegistry tests ---


class TestToolRegistry:
    def test_register_and_get(self) -> None:
        reg = ToolRegistry()
        spec = _make_tool("repo.read_file")
        reg.register(spec)
        assert reg.get("repo.read_file") is spec

    def test_duplicate_tool_name_fails(self) -> None:
        reg = ToolRegistry()
        reg.register(_make_tool("dup.tool"))
        with pytest.raises(ValueError, match="Duplicate tool name"):
            reg.register(_make_tool("dup.tool"))

    def test_unknown_tool_name_raises_error(self) -> None:
        reg = ToolRegistry()
        with pytest.raises(ToolNotFoundError) as exc_info:
            reg.get("nonexistent.tool")
        assert exc_info.value.tool_name == "nonexistent.tool"

    def test_tool_count(self) -> None:
        reg = ToolRegistry()
        assert reg.tool_count() == 0
        reg.register(_make_tool("a.a"))
        reg.register(_make_tool("b.b", namespace="other"))
        assert reg.tool_count() == 2

    def test_namespace_count(self) -> None:
        reg = ToolRegistry()
        reg.register(_make_tool("a.a", namespace="ns1"))
        reg.register(_make_tool("a.b", namespace="ns1"))
        reg.register(_make_tool("b.b", namespace="ns2"))
        assert reg.namespace_count() == 2

    def test_namespaces_grouping(self) -> None:
        reg = ToolRegistry()
        reg.register(_make_tool("r.read", namespace="repo"))
        reg.register(_make_tool("r.write", namespace="repo"))
        reg.register(_make_tool("t.run", namespace="tests"))
        ns = reg.namespaces()
        assert "repo" in ns
        assert "tests" in ns
        assert "r.read" in ns["repo"]
        assert "t.run" in ns["tests"]

    def test_all_names_sorted(self) -> None:
        reg = ToolRegistry()
        reg.register(_make_tool("z.tool"))
        reg.register(_make_tool("a.tool"))
        assert reg.all_names() == ["a.tool", "z.tool"]

    def test_has(self) -> None:
        reg = ToolRegistry()
        reg.register(_make_tool("exists"))
        assert reg.has("exists") is True
        assert reg.has("nope") is False

    def test_visible_specs(self) -> None:
        reg = ToolRegistry()
        s1 = _make_tool("a")
        s2 = _make_tool("b")
        reg.register(s1)
        reg.register(s2)
        result = reg.visible_specs(["a"])
        assert len(result) == 1
        assert result[0].name == "a"

    def test_visible_specs_ignores_unknown(self) -> None:
        reg = ToolRegistry()
        reg.register(_make_tool("a"))
        result = reg.visible_specs(["a", "nonexistent"])
        assert len(result) == 1

    def test_tools_for_state(self) -> None:
        reg = ToolRegistry()
        s1 = ToolSpec(
            name="r.read",
            namespace="repo",
            input_model=EchoInput,
            output_model=EchoOutput,
            visible_in_states=[AgentState.DISCOVER_REPO, AgentState.MAP_IMPACT],
        )
        s2 = ToolSpec(
            name="t.run",
            namespace="tests",
            input_model=EchoInput,
            output_model=EchoOutput,
            visible_in_states=[AgentState.VERIFY],
        )
        reg.register(s1)
        reg.register(s2)
        result = reg.tools_for_state(AgentState.DISCOVER_REPO)
        assert len(result) == 1
        assert result[0].name == "r.read"

    def test_to_openai_tools(self) -> None:
        reg = ToolRegistry()
        reg.register(_make_tool("a.b"))
        tools = reg.to_openai_tools()
        assert len(tools) == 1
        assert tools[0]["type"] == "function"
        assert tools[0]["function"]["name"] == "a.b"

    def test_to_openai_tools_filtered(self) -> None:
        reg = ToolRegistry()
        reg.register(_make_tool("a"))
        reg.register(_make_tool("b"))
        tools = reg.to_openai_tools(["a"])
        assert len(tools) == 1

    def test_snapshot(self) -> None:
        reg = ToolRegistry()
        reg.register(_make_tool("x.y"))
        snap = reg.snapshot()
        assert snap["tool_count"] == 1
        assert snap["namespace_count"] == 1
        assert "x.y" in snap["tools"]

    def test_namespace_count_zero(self) -> None:
        reg = ToolRegistry()
        assert reg.namespace_count() == 0
