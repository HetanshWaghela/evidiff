"""Regression tests for live-run robustness fixes surfaced by stress testing.

Each test pins a fragility that a live model intermittently triggered:
- array-index paths in $from_tool references
- unresolved references must not leak into tool arguments
- alternate namespace separators (``::``/``__``) resolve to the dotted name
- ``environment`` supplied as a shell-style string coerces to a dict
"""

from __future__ import annotations

from evidiff.runtime.agent import _coerce_ref, _resolve_ref, resolve_references
from evidiff.runtime.registry import ToolRegistry
from evidiff.tools.catalog import build_tool_catalog
from evidiff.tools.tests import RunCommandInput


def test_resolve_ref_supports_array_index() -> None:
    results = {"tests.detect_commands": {"output": {"commands": [{"command": "pytest"}]}}}
    ref = {"$from_tool": "tests.detect_commands", "path": "output.commands[0].command"}
    assert _resolve_ref(ref, results) == "pytest"


def test_resolve_ref_unresolved_returns_none() -> None:
    # Source tool has not produced output yet: must yield None (not the raw ref)
    # so the caller can drop it and fall back to the field default.
    ref = {"$from_tool": "tests.detect_commands", "path": "output.commands[0]"}
    assert _resolve_ref(ref, {}) is None


def test_resolve_references_drops_array_miss_to_none() -> None:
    results = {"t": {"output": {"commands": []}}}
    args = {"command": {"$from_tool": "t", "path": "output.commands[0]"}}
    resolved = resolve_references(args, results)
    assert resolved["command"] is None


def test_resolve_references_parses_stringified_ref() -> None:
    # Model emitted the ref as a JSON *string* instead of an object.
    results = {"tests.detect_commands": {"output": {"commands": [{"command": "pytest"}]}}}
    args = {"command": '{"$from_tool": "tests.detect_commands", "path": "output.commands[0].command"}'}
    resolved = resolve_references(args, results)
    assert resolved["command"] == "pytest"


def test_coerce_ref_rejects_plain_strings() -> None:
    assert _coerce_ref("python -m pytest") is None
    assert _coerce_ref({"$from_tool": "t", "path": "output"}) is not None
    assert _coerce_ref('{"$from_tool": "t", "path": "output"}') is not None


def test_registry_get_normalizes_separators() -> None:
    registry = ToolRegistry()
    for spec in build_tool_catalog():
        registry.register(spec)
    canonical = registry.get("repo.git_diff")
    assert registry.get("repo::git_diff").name == canonical.name
    assert registry.get("repo__git_diff").name == canonical.name


def test_run_command_input_coerces_environment_string() -> None:
    model = RunCommandInput(environment="PYTHONPATH='.evidiff_support:.' FOO=bar")
    assert model.environment == {"PYTHONPATH": ".evidiff_support:.", "FOO": "bar"}


def test_run_command_input_environment_dict_unchanged() -> None:
    model = RunCommandInput(environment={"A": "b"})
    assert model.environment == {"A": "b"}


def test_build_impact_graph_augments_partial_usage_matches(tmp_path) -> None:
    """A weak model that passes only 1 usage match must not starve the recipe.

    Regression for a live stall: when the model supplied a partial usage list,
    the deterministic repo scan was skipped and plan_recipe looped on 0 hunks.
    The scan now always runs and unions with model-supplied matches.
    """
    import asyncio

    from evidiff.tools.migration import BuildImpactGraphInput, build_impact_graph

    app = tmp_path / "app"
    app.mkdir()
    (app / "models.py").write_text(
        "def a(u):\n    return u.dict()\n\ndef b(o):\n    return o.dict()\n"
    )
    rule = {
        "id": "rule_1",
        "kind": "renamed_api",
        "old_symbol": ".dict(",
        "new_symbol": ".model_dump(",
    }
    # Model passes only one (incomplete) usage match.
    partial = [{
        "rule_id": "rule_1", "file_path": "models.py", "line_start": 2,
        "line_end": 2, "symbol": ".dict(", "match_kind": "call", "confidence": 0.5,
    }]
    out = asyncio.run(build_impact_graph(BuildImpactGraphInput(
        rules=[rule], usage_matches=partial, repo_root=str(app),
    )))
    matches = out.impact_graph["usage_matches"]
    # Both .dict( sites discovered; the model-passed one is not double-counted.
    lines = sorted(m["line_start"] for m in matches)
    assert lines == [2, 5], lines


def test_build_verification_report_coerces_dict_selected_tests() -> None:
    from evidiff.tools.tests import BuildVerificationReportInput

    model = BuildVerificationReportInput(
        selected_tests=[{"name": "pytest", "command": "python -m pytest", "type": "pytest"}]
    )
    assert model.selected_tests == ["pytest"]


def test_model_client_modes_distinguish_live_from_replay() -> None:
    from evidiff.runtime.model_client import (
        FakeModelClient,
        GroqModelClient,
        OpenCodeModelClient,
    )

    assert FakeModelClient().mode == "DETERMINISTIC REPLAY"
    assert GroqModelClient(model_tool="m").mode.startswith("LIVE")
    assert OpenCodeModelClient(model_tool="deepseek-v4-flash").mode.startswith("LIVE")


def test_run_started_event_records_mode() -> None:
    import asyncio

    from evidiff.runtime.agent import AgentRuntime
    from evidiff.runtime.events import EventType
    from evidiff.runtime.model_client import FakeModelClient
    from evidiff.runtime.registry import ToolRegistry

    registry = ToolRegistry()
    for spec in build_tool_catalog():
        registry.register(spec)
    runtime = AgentRuntime(model_client=FakeModelClient(), registry=registry, goal="g")
    asyncio.run(runtime.run())
    started = next(e for e in runtime.events if e.event_type == EventType.RUN_STARTED)
    assert started.mode == "DETERMINISTIC REPLAY"
