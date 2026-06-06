# Agent Execution Contract

This repository is for building **Evidiff**, an autonomous repository automation and deep research agent for evidence-backed dependency/API migrations.

Follow these files in order:

1. `ASSIGNMENT.md` - scoring rubric.
2. `PLAN.md` - canonical implementation plan.
3. `WEDGE_RESEARCH.md` - domain justification.
4. `COMPETITOR_ANALYSIS.md` - architecture grounding.
5. `IMPLEMENTATION_PROMPTS.md` - phase prompts and regression strategy.

Earlier PatchPilot, DiligencePilot, and AgentGauntlet ideas are superseded.

## Mandatory Discipline

- Do not paste or preserve raw chat prompts in repository files.
- Use a fresh implementation session for recorded traces.
- Use Groq as the LLM provider.
- Keep live Groq calls optional in tests; deterministic tests use `FakeModelClient`.
- Do not build a generic coding agent.
- Do not build a generic deep research report writer.
- The core invariant is evidence-locked patching: no automatic patch without source -> rule -> usage -> verification links.
- Tool selection must be model-driven through `AgentDecision` or Groq local tool calls and registry lookup.
- Do not implement a giant conditional dispatcher.
- Subagents must run child runtimes with scoped registries, child event ledgers, child budgets, and structured results.
- Treat `paymentsdk_v2` as the submission-core vertical slice. Do not overbuild unrelated migrations before that works.

## Compound Engineering Workflow

Use Compound Engineering if available:

```text
/ce:plan "Implement Evidiff Phase N from PLAN.md"
/deepen-plan docs/plans/<generated-plan>.md
/ce:work docs/plans/<generated-plan>.md
/ce:review
/ce:compound
```

If unavailable, manually produce equivalent artifacts:

- `docs/plans/YYYY-MM-DD-phase-N-<name>-plan.md`
- `docs/reviews/YYYY-MM-DD-phase-N-review.md`
- `docs/solutions/<category>/<slug>.md`

High-risk phases require deeper review:

- Groq model client and tool-call loop.
- Tool registry and no hand-routed dispatcher.
- Evidence/rule/impact/recipe models.
- Subagent orchestration.
- Context compaction.
- Patch application and policy boundaries.
- Eval harness.

## Before Editing

1. Read `ASSIGNMENT.md`, `PLAN.md`, `WEDGE_RESEARCH.md`, `COMPETITOR_ANALYSIS.md`, and this file.
2. Check current files and git status.
3. Identify the current phase.
4. Create or update the phase plan under `docs/plans/`.
5. State the files you intend to modify.
6. Add or update tests with the implementation.

## Implementation Standards

- Python 3.11+.
- Pydantic models for all public tool inputs and outputs.
- `pathlib.Path` for filesystem paths.
- JSONL run events under `artifacts/runs/<run_id>/events.jsonl`.
- OpenTelemetry spans for model calls, tool calls, retries, rate-limit waits, subagents, context compaction, and eval cases.
- Typed errors from `evidiff.runtime.errors`.
- Redact secrets, especially `GROQ_API_KEY`.
- File writes are constrained to target repo and artifact root.
- Network tools require `--allow-network` unless reading fixture corpus.
- Shell execution is allowlisted.

## Groq Rules

- Use OpenAI-compatible base URL: `https://api.groq.com/openai/v1`.
- Read `GROQ_API_KEY` from environment.
- Tool-selection calls use local tool calling.
- Structured extraction calls use separate structured output requests.
- Do not combine Groq structured outputs with tool use in the same request.
- Handle 429s with exponential backoff and `retry-after` when present.
- Tests should mock Groq HTTP responses unless explicitly gated by `EVIDIFF_LIVE_GROQ=1`.

## Proof Rules

- Registry exposes at least 50 tools across at least 4 namespaces.
- Current plan lists 67 tools. Keep the registry coherent, but implement behavior in tiers:
  - Tier A: demo-critical tools, fully implemented.
  - Tier B: deterministic fixture-backed tools.
  - Tier C: typed tools that return clear `unsupported_in_demo` style structured results.
- The long-horizon demo must have 20+ parent-visible tool calls.
- Demo must have at least two subagent runs: `source_researcher` and `migration_reviewer`.
- `impact_analyst` and `test_failure_analyst` are stretch unless the core demo is already working.
- Context compaction must be forced in demo/tests and preserve artifact refs.
- Every automatic patch hunk must link to source cards, migration rules, usage matches, and verification refs.
- Dossier must distinguish "tests passed" from "migration proven."
- Composition chains must be tested, not only documented.

## Preferred Commands

After scaffold:

```bash
python -m pytest
python -m pytest tests/unit
python -m pytest tests/integration
evidiff tools list --json
python scripts/demo_paymentsdk_migration.py
evidiff eval --cases evals/cases.yaml
```

Optional live Groq smoke:

```bash
EVIDIFF_LIVE_GROQ=1 python -m pytest tests/live
```

## Review Checklist

- 50+ tools and 4+ namespaces.
- Groq local tool-call loop implemented correctly.
- Structured extraction is separate from tool use.
- No hand-routed dispatcher.
- Evidence plane, rule plane, repo intelligence plane, transformation plane, verification plane, dossier plane exist.
- Real subagents use child runtimes and scoped registries.
- Long-horizon demo passes.
- Evaluation harness writes reports.
- MEMO is one page.
