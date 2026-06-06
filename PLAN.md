# Evidiff Build Plan

Date prepared: 2026-06-03

This is the canonical implementation plan. It supersedes the earlier PatchPilot, DiligencePilot, and AgentGauntlet explorations. Keep `ASSIGNMENT.md` as the rubric, `WEDGE_RESEARCH.md` as the domain justification, and `COMPETITOR_ANALYSIS.md` as the architecture grounding.

## Project

Build **Evidiff**, an autonomous repository automation and deep research agent for evidence-backed dependency/API migrations.

One-line pitch:

> Evidiff researches upstream dependency/API/spec changes, maps them to repository-specific impact, generates a migration recipe, applies a minimal patch, verifies it, and writes a PR-ready migration dossier where every patch hunk links back to source evidence.

This fits the assignment under both selected domains:

- **Repository automation:** reads manifests, lockfiles, code, symbols, tests, CI, diffs, applies patches, and produces PR artifacts.
- **Deep research:** researches upstream release notes, migration guides, changelogs, advisories, issue threads, examples, and source credibility before touching code.

## Why This Is Worth Building

Generic coding agents can patch code. Generic deep research agents can cite docs. Renovate and Dependabot can open version-update PRs. OpenRewrite and GritQL can apply codemods when recipes exist.

The unresolved wedge is:

```text
Which upstream changes actually matter to this repository, where do they matter, what patch follows from the evidence, and what verification proves it?
```

Evidiff specializes in that closed loop:

```text
SourceCard -> MigrationClaim -> MigrationRule -> UsageMatch -> ImpactGraph -> MigrationRecipe -> PatchHunk -> VerificationReport -> MigrationDossier
```

Every automatic edit must be evidence-locked. If a proposed change cannot be traced from upstream source to repo usage to verification result, the agent must mark it as unproven rather than silently patching.

## Assignment Proof Matrix

| Requirement | Evidiff proof artifact | Test/demo proof |
| --- | --- | --- |
| 50+ tools across 4+ namespaces | `artifacts/tool_registry.json`, `docs/tool_contracts.md` | Registry contract test asserts 50+ tools, 4+ namespaces, unique names, valid schemas |
| Model-driven selection | `AgentRuntime` receives Groq model tool calls and dispatches by registry lookup only | Unit test rejects namespace/task conditional routers; fake model script follows same decision shape |
| Real subagent | `subagents.spawn_source_researcher`, `spawn_impact_analyst`, `spawn_migration_reviewer` create child runtimes | Integration test asserts child run ID, parent run ID, scoped registry, child event stream, structured result |
| 20+ tool calls | `scripts/demo_paymentsdk_migration.py` | Demo asserts parent-visible tool calls >= 20 and at least two subagent runs |
| Explicit context strategy | `runtime/context.py`, `WorkingMemory`, compaction events, artifact refs | Forced low-threshold compaction test verifies artifact refs survive |
| Production scaffolding | policy, retries, rate limits, typed errors, JSONL events, OpenTelemetry, evals, tests, Dockerfile | Unit and integration tests; demo artifacts under `artifacts/runs/<run_id>/` |
| Composable IO | Evidence/rule/impact/recipe/verification Pydantic models | Composition tests for source cards -> rules -> graph -> recipe -> patch -> dossier |

## Competitor Lessons To Borrow

Use `COMPETITOR_ANALYSIS.md` for the full comparison. The implementation should borrow the durable intermediate representations from competitors, not clone their surface area.

- Renovate: package-manager adapters and datasource/version separation.
- Dependabot Core: file fetcher, manifest parser, update checker, file updater boundaries.
- OpenRewrite: migration recipes before edits.
- GritQL: declarative search/rewrite patterns, avoiding naive string replacement.
- Aider: compact repository maps instead of full-context dumps.
- SWE-agent: controlled Agent-Computer Interface, not arbitrary shell access.
- OpenHands: event streams, sandbox boundaries, child run artifacts.
- Open Deep Research: supervisor/researcher decomposition.

Evidiff's differentiator:

```text
source evidence -> migration rule -> repository impact -> transformation recipe -> patch hunk -> verification evidence
```

## Groq LLM Strategy

We will use **Groq** as the LLM provider.

Groq official constraints and design implications:

- Groq is OpenAI-compatible with base URL `https://api.groq.com/openai/v1`. Source: https://console.groq.com/docs/openai
- Local tool calling requires our application to orchestrate the loop and execute tools locally. Source: https://console.groq.com/docs/tool-use/local-tool-calling
- Groq rate limits are organization-level and expose response headers including `retry-after`, `x-ratelimit-remaining-requests`, and token reset headers. Source: https://console.groq.com/docs/rate-limits
- Structured Outputs strict mode is supported only on select models such as `openai/gpt-oss-20b` and `openai/gpt-oss-120b`, and streaming/tool use are not currently supported with Structured Outputs. Source: https://console.groq.com/docs/structured-outputs

Design:

- `GroqModelClient` wraps OpenAI-compatible chat completions.
- Tool-selection calls use Groq local tool calling with `tool_choice="auto"`.
- Strict structured extraction calls use structured outputs separately, not in the same request as tool use.
- JSON fallback mode is available for models that do not support strict structured outputs.
- Rate limiting reads Groq rate-limit headers and obeys `retry-after` on 429.
- Live Groq calls are optional for tests. The deterministic demo uses `FakeModelClient` but the runtime path is identical.
- `GROQ_API_KEY`, `GROQ_MODEL_TOOL`, and `GROQ_MODEL_STRUCTURED` live in `.env.example`.

Recommended defaults:

```text
GROQ_MODEL_TOOL=openai/gpt-oss-120b
GROQ_MODEL_STRUCTURED=openai/gpt-oss-120b
GROQ_BASE_URL=https://api.groq.com/openai/v1
```

Operational rule:

- Never send more than the tool subset relevant to the current phase if we are near Groq tool/context limits. The full registry remains coherent, but the context manager may expose a filtered relevant registry view with documented selection criteria.

## Product Story

Primary user story:

> As an engineer, I want to evaluate and execute a risky dependency/API migration. Evidiff researches upstream evidence, identifies impacted code paths, creates a minimal evidence-linked patch, runs focused verification, and gives me a PR dossier I can trust.

Demo task:

```text
Upgrade tests/fixtures/shop_app from paymentsdk 1.4.0 to paymentsdk 2.0.0 using the fixture upstream migration corpus. Apply only evidence-backed changes, verify the migration, and write a PR dossier.
```

Reviewer should see:

- upstream migration docs parsed into source cards and migration rules,
- old payment API usage discovered in repository code,
- impact graph built from concrete usage matches,
- migration recipe generated before patching,
- patch applied and tests run,
- first test run exposing a missed indirect path,
- test failure analyst subagent diagnosing it,
- second patch and passing tests,
- migration reviewer subagent checking evidence links,
- final dossier connecting every changed file to evidence and verification.

## Acceptance Criteria

Hard:

- `evidiff tools list --json` reports 50+ tools across 4+ namespaces.
- `evidiff run --repo tests/fixtures/shop_app --upgrade paymentsdk:1.4.0->2.0.0 --research-corpus tests/fixtures/upstream/paymentsdk_v2 --fake-model-script tests/fixtures/scripts/paymentsdk_v2_migration.yaml` completes.
- The demo has at least 20 parent-visible tool calls.
- The demo has at least two child subagent runs.
- At least one `context.compacted` event appears.
- `artifacts/runs/<run_id>/events.jsonl` exists.
- `artifacts/runs/<run_id>/migration_dossier.md` exists.
- Every patch hunk in the dossier links to source, rule, usage match, and verification result.
- `pytest` passes unit and integration tests.
- `evidiff eval --cases evals/cases.yaml` writes JSON and Markdown reports.

Soft:

- README explains the architecture in under five minutes.
- Commit history follows phases.
- MEMO is one page and honest about cuts.
- Video shows at least one human/model divergence, preferably why we rejected a generic coding-agent design and built evidence-locked patching.

## Five-Day Submission Core

Depth matters more than broad completion. The submission must prioritize one polished vertical slice over a multi-week product surface.

Hard implementation scope:

- One complete migration fixture: `paymentsdk_v2`.
- 50+ registered tools across 4+ namespaces; the plan lists 67, but behavior is tiered.
- 14-18 demo-critical tools deeply implemented.
- Two real subagents deeply implemented:
  - `subagents.spawn_source_researcher`
  - `subagents.spawn_migration_reviewer`
- One deterministic long-horizon demo with 20+ parent-visible tool calls.
- One full eval case, `paymentsdk_v2`, plus architecture trace checks.
- One lightweight source-ranking eval, `bad_source_trap`.
- Thin OpenTelemetry-compatible tracing or structured span events. A full collector stack is stretch.
- Groq adapter with mocked tests and optional live smoke. The main demo must be deterministic.

Stretch scope:

- `subagents.spawn_impact_analyst`
- `subagents.spawn_test_failure_analyst`
- additional eval cases: `authlib_v3`, `logger_v5`, `unsafe_dependency_choice`
- richer TypeScript parsing
- real web research beyond fixture corpus
- full OTLP exporter wiring

Tool behavior tiers:

- Tier A: demo-critical tools. Fully implemented and integration-tested.
- Tier B: deterministic fixture-backed tools. Useful behavior for the fixture and schema-valid outputs.
- Tier C: coherent typed tools that return `unsupported_in_demo` or empty structured results with clear status when outside the five-day slice.

The registry must remain coherent at 50+ tools, but the MEMO should honestly say which tools are Tier A/B/C.

## Repository Layout

```text
.
|-- AGENTS.md
|-- ASSIGNMENT.md
|-- COMPETITOR_ANALYSIS.md
|-- DOMAIN_RESEARCH.md
|-- MEMO.md
|-- PLAN.md
|-- README.md
|-- WEDGE_RESEARCH.md
|-- compound-engineering.local.md
|-- pyproject.toml
|-- .env.example
|-- .gitignore
|-- Dockerfile
|-- docker-compose.yml
|-- Makefile
|-- src/
|   `-- evidiff/
|       |-- __init__.py
|       |-- cli.py
|       |-- config.py
|       |-- runtime/
|       |   |-- agent.py
|       |   |-- artifacts.py
|       |   |-- context.py
|       |   |-- errors.py
|       |   |-- events.py
|       |   |-- executor.py
|       |   |-- model_client.py
|       |   |-- policy.py
|       |   |-- rate_limit.py
|       |   |-- registry.py
|       |   |-- retry.py
|       |   |-- subagents.py
|       |   `-- tracing.py
|       |-- models/
|       |   |-- evidence.py
|       |   |-- dependency.py
|       |   |-- impact.py
|       |   |-- migration.py
|       |   |-- verification.py
|       |   `-- dossier.py
|       |-- tools/
|       |   |-- research.py
|       |   |-- dependency.py
|       |   |-- repo.py
|       |   |-- symbols.py
|       |   |-- migration.py
|       |   |-- tests.py
|       |   |-- report.py
|       |   |-- eval.py
|       |   `-- subagents.py
|       |-- evaluators/
|       |   |-- cases.py
|       |   |-- metrics.py
|       |   `-- runner.py
|       `-- demo/
|           |-- fixture_builder.py
|           `-- scripted_runs.py
|-- tests/
|   |-- unit/
|   |-- integration/
|   `-- fixtures/
|       |-- shop_app/
|       |-- upstream/
|       `-- scripts/
|-- docs/
|   |-- plans/
|   |-- reviews/
|   |-- solutions/
|   |-- tool_contracts.md
|   `-- VIDEO_SCRIPT.md
|-- evals/
|   |-- cases.yaml
|   `-- README.md
`-- scripts/
    |-- demo_paymentsdk_migration.py
    |-- export_trace.py
    `-- smoke.sh
```

## Core Architecture

Build six typed planes plus a common agent runtime.

## Senior Architecture Contract

Evidiff must be implemented as a stateful migration control system, not a linear prompt script. The runtime owns state transitions, evidence promotion rules, artifact storage, policy, and subagent isolation. The model chooses tools and proposes structured objects, but code enforces every invariant.

### Execution State Machine

Use an explicit state machine in `runtime/agent.py`.

```text
INIT
  -> DISCOVER_REPO
  -> RESEARCH_UPSTREAM
  -> EXTRACT_RULES
  -> MAP_IMPACT
  -> PLAN_RECIPE
  -> APPLY_PATCH
  -> VERIFY
  -> REVIEW
  -> DOSSIER
  -> DONE
```

Error and recovery states:

```text
ANY_STATE -> BLOCKED_POLICY
ANY_STATE -> BLOCKED_EVIDENCE
ANY_STATE -> BLOCKED_BUDGET
VERIFY -> ANALYZE_FAILURE -> PLAN_RECIPE
REVIEW -> PLAN_RECIPE
```

Rules:

- The model may choose tools within a state, but code owns legal state transitions.
- Each state declares required input artifacts and produced output artifacts.
- A state cannot advance until its promotion gate passes.
- State transitions are logged as `state.transition` events.

First-class state contracts:

```python
class StateSpec(BaseModel):
    state: AgentState
    required_artifact_types: list[ArtifactType]
    produced_artifact_types: list[ArtifactType]
    visible_tool_names: list[str]
    legal_next_states: list[AgentState]
    recovery_states: list[AgentState]
    gate_name: str

class PromotionGateResult(BaseModel):
    passed: bool
    missing_artifacts: list[str]
    failed_invariants: list[str]
    next_state: AgentState | None
    blocked_reason: str | None
```

`StateSpec` and gate checks must be executable code. They cannot be scattered as comments inside tools.

Concrete run state:

```python
class RunState(BaseModel):
    run_id: str
    parent_run_id: str | None
    current_state: AgentState
    goal: str
    budget: RunBudget
    plan: list[PlanItem]
    events: list[EventRef]
    artifact_manifest_id: str
    working_memory_id: str
    accepted_child_results: list[str]
    rejected_child_results: list[str]
    risk_flags: list[RiskFlag]
    terminal_result: TerminalResult | None
```

Only the runtime state controller can update `current_state`.

### Promotion Gates

Promotion gates prevent shallow agent behavior.

| From state | Required proof before advancing |
| --- | --- |
| `DISCOVER_REPO -> RESEARCH_UPSTREAM` | dependency target found in manifest or explicit user override |
| `RESEARCH_UPSTREAM -> EXTRACT_RULES` | at least one accepted official/source-of-truth source card |
| `EXTRACT_RULES -> MAP_IMPACT` | every migration rule has source claim IDs |
| `MAP_IMPACT -> PLAN_RECIPE` | impact graph exists; no high-confidence rule is unsearched |
| `PLAN_RECIPE -> APPLY_PATCH` | recipe validates; evidence link coverage is 1.0 for automatic patching |
| `APPLY_PATCH -> VERIFY` | patch artifact exists; changed files are inside repo |
| `VERIFY -> REVIEW` | verification report exists, even if failing |
| `REVIEW -> DOSSIER` | reviewer subagent result exists, or timeout is recorded with risk |
| `DOSSIER -> DONE` | dossier contains source, rule, usage, patch, verification links |

If a gate fails, the agent must either gather missing evidence, downgrade the change to "unproven/no patch", or stop with a typed blocked result. It must not silently continue.

### Artifact Store Contract

Every non-trivial output is stored as an artifact and referenced by ID.

```text
artifacts/runs/<run_id>/
|-- events.jsonl
|-- registry_snapshot.json
|-- working_memory.json
|-- sources/
|   |-- source_cards.json
|   `-- raw/
|-- rules/
|   `-- migration_rules.json
|-- impact/
|   `-- impact_graph.json
|-- recipes/
|   `-- migration_recipe.json
|-- patches/
|   |-- planned_patch.diff
|   `-- applied_patch.diff
|-- verification/
|   |-- test_output.txt
|   `-- verification_report.json
|-- subagents/
|   `-- <child_run_id>/
|       |-- events.jsonl
|       `-- result.json
`-- migration_dossier.md
```

Artifact rules:

- Artifacts are immutable after write; corrections create new artifact IDs.
- Artifact IDs are content-addressed or include a content hash.
- Artifact writes use temp-file write plus atomic rename.
- Artifact manifest records schema version, content hash, artifact type, writer tool, and parent artifact IDs.
- Artifact path validation must resolve symlinks and reject path escapes.
- Events reference artifacts by ID, not by embedding large content.
- Context compaction may summarize artifacts but cannot drop their IDs.
- Tests must verify every artifact ID in the final dossier resolves.

### Evidence Graph

Implement a typed graph, not loose lists.

Node types:

- `SourceCard`
- `MigrationClaim`
- `MigrationRule`
- `UsageMatch`
- `PatchHunkPlan`
- `PatchHunk`
- `TestTarget`
- `VerificationResult`
- `ReviewFinding`

Edge types:

- `supports`: source/claim supports a rule.
- `matches`: rule matches repo usage.
- `plans`: usage/rule produces patch hunk plan.
- `changes`: patch hunk modifies usage.
- `verifies`: test/check verifies hunk or rule.
- `challenges`: review finding challenges hunk/rule/evidence.

Invariant:

```text
For every automatic PatchHunk:
  exists path SourceCard -> MigrationClaim -> MigrationRule -> UsageMatch -> PatchHunkPlan -> PatchHunk -> VerificationResult
```

This invariant is the product. It must be enforced in code and tested.

`MigrationRecipe.evidence_link_coverage` must be computed from the evidence graph. The model may propose a value, but the runtime must ignore it and recompute coverage before patching.

### Confidence And Risk Policy

Use deterministic thresholds for demo cases:

- `authority_score >= 0.75` for source cards used in automatic patching.
- `MigrationRule.confidence >= 0.80` for automatic patching.
- `UsageMatch.confidence >= 0.70` for automatic patch planning.
- `MigrationRecipe.evidence_link_coverage == 1.0`.

Risk levels:

- `proven`: evidence path complete and verification passed.
- `verified_but_not_proven`: tests passed but evidence path incomplete.
- `evidence_backed_but_unverified`: evidence path complete but verification failed/unavailable.
- `unproven`: missing evidence path; no automatic patch allowed.

The dossier must use these exact categories.

### Model Boundary

The model is not trusted with invariants.

Allowed model responsibilities:

- choose next tool,
- summarize source content,
- propose migration claims,
- propose migration rules,
- propose patch hunk plans,
- draft dossier prose.

Code-enforced responsibilities:

- schema validation,
- state transitions,
- evidence graph integrity,
- policy boundaries,
- confidence thresholds,
- artifact immutability,
- patch path confinement,
- test command allowlist,
- subagent tool scope,
- final dossier completeness.

This separation is what makes the architecture production-shaped.

### Tool Visibility Policy

The registry may contain 67 tools, but the model should not see all tools on every step.

Each state exposes a deterministic subset:

- `DISCOVER_REPO`: dependency, repo, symbols read-only tools.
- `RESEARCH_UPSTREAM`: `research.*` tools.
- `EXTRACT_RULES`: research read tools and migration extraction tools.
- `MAP_IMPACT`: `repo.*`, `symbols.*`, `dependency.*`, and `migration.build_impact_graph`.
- `PLAN_RECIPE`: migration planning and report read tools.
- `APPLY_PATCH`: `migration.apply_recipe` and `migration.apply_patch` only after gate pass.
- `VERIFY`: tests and verification tools.
- `REVIEW`: `migration.review_patch_links`, `repo.git_diff`, `report.read_evidence_graph`, and subagent tools.
- `DOSSIER`: report and eval tools.

The filtered registry view must be logged in each model call event so reviewers can see model-driven selection without prompt overload.

### Evidence Plane

Purpose: gather, normalize, and score upstream sources.

Core models:

```python
class SourceCard(BaseModel):
    id: str
    url: str
    title: str
    source_type: Literal["official_docs", "release_notes", "changelog", "advisory", "issue", "example", "blog", "fixture"]
    authority_score: float
    recency_score: float
    fetched_at: datetime
    claims: list[str]
    content_artifact_id: str

class MigrationClaim(BaseModel):
    id: str
    text: str
    source_card_id: str
    quote: str
    confidence: float
```

Invariant: no migration rule may exist without at least one `MigrationClaim`.

### Rule Plane

Purpose: convert source evidence into structured migration rules.

```python
class MigrationRule(BaseModel):
    id: str
    kind: Literal["removed_api", "renamed_api", "signature_change", "behavior_change", "config_change", "security_constraint"]
    old_symbol: str | None
    new_symbol: str | None
    condition: str
    replacement_guidance: str
    source_claim_ids: list[str]
    confidence: float
```

Invariant: low-confidence rules can inspect/report but cannot trigger automatic patches.

### Repository Intelligence Plane

Purpose: map migration rules to actual repository usage.

```python
class UsageMatch(BaseModel):
    id: str
    rule_id: str
    file_path: str
    line_start: int
    line_end: int
    symbol: str
    match_kind: Literal["import", "call", "config", "test", "doc"]
    confidence: float

class ImpactGraph(BaseModel):
    nodes: list[ImpactNode]
    edges: list[ImpactEdge]
    usage_matches: list[UsageMatch]
    affected_tests: list[TestTarget]
    unresolved_risks: list[str]
```

Invariant: patch plans must reference `UsageMatch` IDs, not just file names.

### Transformation Plane

Purpose: generate and apply migration recipes.

```python
class PatchHunkPlan(BaseModel):
    id: str
    file_path: str
    usage_match_ids: list[str]
    migration_rule_ids: list[str]
    strategy: Literal["mechanical_replace", "manual_edit", "config_update", "test_update"]
    rationale: str

class MigrationRecipe(BaseModel):
    id: str
    hunk_plans: list[PatchHunkPlan]
    safety_constraints: list[str]
    evidence_link_coverage: float
```

Invariant: `evidence_link_coverage` must be 1.0 before automatic patching in demo cases.

### Verification Plane

Purpose: prove or reject the patch.

```python
class VerificationReport(BaseModel):
    selected_tests: list[TestTarget]
    commands_run: list[CommandResult]
    static_checks: list[StaticCheckResult]
    failures: list[TestFailure]
    passed: bool
    coverage_notes: list[str]
```

Invariant: final dossier distinguishes "tests passed" from "migration proven." Passing tests alone is insufficient.

### Dossier Plane

Purpose: produce reviewer-facing PR artifacts.

```python
class PatchHunkEvidence(BaseModel):
    file_path: str
    hunk_id: str
    source_card_ids: list[str]
    migration_rule_ids: list[str]
    usage_match_ids: list[str]
    verification_refs: list[str]

class MigrationDossier(BaseModel):
    summary: str
    dependency_change: str
    accepted_sources: list[SourceCard]
    migration_rules: list[MigrationRule]
    impact_graph_artifact_id: str
    patch_summary: list[PatchHunkEvidence]
    verification_report_id: str
    unresolved_risks: list[str]
```

Invariant: every changed file must have at least one `PatchHunkEvidence`.

## Agent Runtime

Runtime responsibilities:

- Maintain `RunState`: goal, plan, event ledger, working memory, artifacts, budgets, risk flags.
- Expose relevant tool schemas to Groq or `FakeModelClient`.
- Accept tool calls from model-shaped decisions.
- Validate Pydantic inputs and outputs.
- Execute tools through policy, rate limit, retry, timeout, tracing, and event logging.
- Compact context explicitly.
- Spawn real child runtimes for subagents.

Core loop:

```python
while not state.done and state.budget.remaining_steps > 0:
    state_spec = state_machine.spec_for(state.current_state)
    visible_tools = registry.visible_specs(state_spec.visible_tool_names)
    prompt = context_manager.build_prompt(state, visible_tools)
    decision = await model_client.next_action(prompt, tools=visible_tools)
    if decision.final:
        return state.record_final(decision.final)
    spec = registry.get(decision.tool_name)
    args = spec.input_model.model_validate(decision.arguments)
    result = await executor.execute(spec, args, state)
    state = state.record_tool_result(result)
    gate = state_machine.evaluate_gate(state)
    state = state_machine.advance_if_allowed(state, gate)
    state = await context_manager.maybe_compact(state)
```

Model-driven selection rule:

- The runtime may filter visible tools for context size, but it may not route by a hand-coded task chain. The final tool choice must be a model-emitted tool name resolved through the registry dictionary.
- Code may enforce legal states and visible tool subsets.
- Code may not choose the next domain tool with `if state == ... then run X`.
- Tests must inspect events and prove every executed domain tool came from a model-shaped decision.

## Context Management

Explicit context objects:

```python
class WorkingMemory(BaseModel):
    goal: str
    active_phase: str
    current_plan: list[PlanItem]
    completed_steps: list[str]
    accepted_sources: list[str]
    migration_rules: list[str]
    impact_graph_refs: list[str]
    patch_refs: list[str]
    verification_refs: list[str]
    open_risks: list[str]
    recent_tool_digest: list[str]
```

Compaction policy:

- Compact after N events or estimated token threshold.
- Summarize old events into `WorkingMemory`.
- Preserve lossless outputs as artifact IDs.
- Emit `context.compacted` event.
- Test with low threshold to force compaction.

## Subagents

Subagents are mandatory. Each subagent creates a fresh `AgentRuntime`, child `run_id`, `parent_run_id`, scoped registry, scoped context, child budget, and child event ledger.

Subagent contract:

```python
class SubagentEnvelope(BaseModel):
    child_run_id: str
    parent_run_id: str
    agent_name: str
    task: str
    allowed_tools: list[str]
    denied_tools: list[str]
    input_artifact_ids: list[str]
    result_artifact_id: str
    tool_call_count: int
    final_status: Literal["completed", "blocked", "failed", "budget_exceeded"]
```

Rules:

- Parent passes artifacts, not raw long context.
- Child receives a registry snapshot written to its artifact folder.
- Child cannot mutate parent `RunState` directly.
- Parent must ingest child result through a typed tool output.
- Parent must record whether child findings were accepted, rejected, or deferred.
- Child recursion is disabled by default. A subagent cannot spawn another subagent unless explicitly enabled for a test case.

### Source Researcher

Purpose: gather and filter upstream evidence without seeing repo code.

Scoped tools:

- `research.search_web`
- `research.fetch_url`
- `research.fetch_release_notes`
- `research.fetch_changelog`
- `research.rank_sources`
- `research.extract_source_cards`

Cannot:

- read repo files,
- apply patches,
- run tests.

Output: `SourceResearchResult`.

Required result schema:

```python
class SourceResearchResult(BaseModel):
    accepted_sources: list[SourceCard]
    rejected_sources: list[RejectedSource]
    migration_claims: list[MigrationClaim]
    unresolved_questions: list[str]
    confidence: float
```

### Impact Analyst

Purpose: map migration rules onto repo usage without using network tools.

Scoped tools:

- `repo.search_text`
- `repo.read_files`
- `symbols.find_imports`
- `symbols.find_call_sites`
- `dependency.read_manifest`
- `migration.build_impact_graph`

Cannot:

- use network,
- apply patches.

Output: `ImpactAnalysisResult`.

Required result schema:

```python
class ImpactAnalysisResult(BaseModel):
    affected_files: list[str]
    usage_matches: list[UsageMatch]
    call_paths: list[CallPath]
    affected_tests: list[TestTarget]
    uncertain_matches: list[UncertainMatch]
```

### Migration Reviewer

Purpose: review diff, evidence links, and verification status.

Scoped tools:

- `repo.git_diff`
- `report.read_evidence_graph`
- `migration.review_patch_links`
- `tests.read_report`

Cannot:

- edit files,
- use network.

Output: `MigrationReviewResult`.

Required result schema:

```python
class MigrationReviewResult(BaseModel):
    verdict: Literal["pass", "needs_changes", "blocked"]
    missing_evidence_links: list[str]
    unsafe_changes: list[ReviewFinding]
    verification_gaps: list[str]
    accepted_hunks: list[str]
    rejected_hunks: list[str]
```

### Test Failure Analyst

Purpose: diagnose failing verification without directly patching.

Scoped tools:

- `tests.read_report`
- `repo.read_files`
- `symbols.find_call_sites`
- `tests.analyze_failures`

Cannot:

- use network,
- apply patches by default.

Output: `TestFailureAnalysisResult`.

Required result schema:

```python
class TestFailureAnalysisResult(BaseModel):
    root_causes: list[TestFailureCause]
    implicated_rules: list[str]
    implicated_usage_matches: list[str]
    suggested_patch_constraints: list[str]
    confidence: float
```

## Tool Inventory

Implement all specs with Pydantic inputs/outputs. Rich behavior is required only for the demo critical path; non-critical tools can have honest minimal behavior.

Every tool is registered through a `ToolSpec`.

```python
class ToolSpec(BaseModel):
    name: str
    namespace: str
    version: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    side_effect: Literal["none", "artifact_write", "repo_write", "network", "shell", "subagent"]
    risk_level: Literal["read", "write", "exec", "network", "destructive"]
    idempotency: Literal["idempotent", "retry_safe", "non_idempotent"]
    policy_scopes: list[str]
    timeout_seconds: int
    retry_policy: RetryPolicy
    visible_in_states: list[AgentState]
    output_artifact_types: list[ArtifactType]
    composes_with: list[str]
```

Tool execution order is fixed:

```text
schema input validation
-> state visibility check
-> centralized policy check
-> rate limit acquire
-> trace attempt start
-> retry wrapper if retry-safe
-> tool function
-> schema output validation
-> artifact write through ArtifactStore
-> event append
```

Retry rules:

- Groq/network transient failures can retry.
- Validation errors never retry.
- Policy denials never retry.
- Non-idempotent repo writes and patch application never retry automatically.
- Shell commands retry only when explicitly marked `retry_safe`.

This is mandatory. Tools must not bypass the executor for file, network, shell, patch, or artifact writes.

### `research`

1. `research.search_web`
2. `research.fetch_url`
3. `research.search_github_issues`
4. `research.search_github_code`
5. `research.fetch_release_notes`
6. `research.fetch_changelog`
7. `research.fetch_migration_guide`
8. `research.rank_sources`
9. `research.extract_source_cards`
10. `research.dedupe_sources`

### `dependency`

11. `dependency.detect_managers`
12. `dependency.read_manifest`
13. `dependency.read_lockfile`
14. `dependency.list_dependencies`
15. `dependency.locate_dependency`
16. `dependency.compare_versions`
17. `dependency.check_advisory`
18. `dependency.update_manifest`
19. `dependency.decision_score`

### `repo`

20. `repo.build_tree`
21. `repo.detect_stack`
22. `repo.search_text`
23. `repo.read_file`
24. `repo.read_files`
25. `repo.find_configs`
26. `repo.find_entrypoints`
27. `repo.git_status`
28. `repo.git_diff`

### `symbols`

29. `symbols.parse_python`
30. `symbols.parse_typescript`
31. `symbols.find_imports`
32. `symbols.find_call_sites`
33. `symbols.find_definitions`
34. `symbols.trace_call_path`
35. `symbols.build_usage_graph`

### `migration`

36. `migration.extract_rules`
37. `migration.classify_breaking_changes`
38. `migration.build_impact_graph`
39. `migration.generate_recipe`
40. `migration.validate_recipe`
41. `migration.apply_recipe`
42. `migration.apply_patch`
43. `migration.review_patch_links`

### `tests`

44. `tests.detect_commands`
45. `tests.select_impacted_tests`
46. `tests.run_command`
47. `tests.run_unit_tests`
48. `tests.analyze_failures`
49. `tests.coverage_for_symbols`
50. `tests.read_report`

### `report`

51. `report.write_pr_dossier`
52. `report.write_evidence_graph`
53. `report.write_risk_register`
54. `report.write_memo`
55. `report.export_trace`
56. `report.read_evidence_graph`

### `eval`

57. `eval.load_cases`
58. `eval.run_case`
59. `eval.score_source_precision`
60. `eval.score_impact_recall`
61. `eval.score_patch_correctness`
62. `eval.score_dependency_decision`
63. `eval.write_report`

### `subagents`

64. `subagents.spawn_source_researcher`
65. `subagents.spawn_impact_analyst`
66. `subagents.spawn_migration_reviewer`
67. `subagents.spawn_test_failure_analyst`

## Composition Chains

Required tested chains:

1. `research.extract_source_cards` -> `migration.extract_rules`.
2. `migration.extract_rules` -> `repo.search_text` -> `symbols.find_call_sites` -> `migration.build_impact_graph`.
3. `migration.build_impact_graph` -> `tests.select_impacted_tests`.
4. `migration.generate_recipe` -> `migration.validate_recipe` -> `migration.apply_recipe`.
5. `tests.run_unit_tests` -> `tests.analyze_failures` -> `subagents.spawn_test_failure_analyst`.
6. `repo.git_diff` -> `migration.review_patch_links` -> `subagents.spawn_migration_reviewer`.
7. `VerificationReport` + `MigrationRecipe` + `ImpactGraph` -> `report.write_pr_dossier`.

## Demo Fixture

Create `tests/fixtures/shop_app`:

- Python package with `paymentsdk==1.4.0`.
- Production code calls:
  - `paymentsdk.charge(amount, token, idempotency_key=None)`
  - `paymentsdk.refund(charge_id, amount=None)`
- One indirect call path is not covered initially.
- Tests cover enough to fail after first migration attempt.

Create `tests/fixtures/upstream/paymentsdk_v2`:

- `migration_guide.md`
- `release_notes.md`
- `changelog.md`
- `advisory.json`
- one stale blog source used for source-ranking eval.

Fixture migration rules:

- `charge(...)` becomes `PaymentClient(api_key).charges.create(...)`.
- `token` becomes `payment_method_id`.
- `idempotency_key` moves to an options object/header.
- `refund(...)` becomes `client.refunds.create(...)`.
- final-sale refunds require explicit `reason`.

## Long-Horizon Demo Trajectory

Expected 25+ calls:

1. `repo.detect_stack`
2. `repo.build_tree`
3. `dependency.detect_managers`
4. `dependency.read_manifest`
5. `dependency.read_lockfile`
6. `dependency.locate_dependency`
7. `subagents.spawn_source_researcher`
8. `research.extract_source_cards`
9. `migration.extract_rules`
10. `migration.classify_breaking_changes`
11. `repo.search_text`
12. `repo.read_files`
13. `symbols.parse_python`
14. `symbols.find_imports`
15. `symbols.find_call_sites`
16. `subagents.spawn_impact_analyst`
17. `migration.build_impact_graph`
18. `tests.detect_commands`
19. `tests.select_impacted_tests`
20. `migration.generate_recipe`
21. `migration.validate_recipe`
22. `migration.apply_recipe`
23. `tests.run_unit_tests`
24. `tests.analyze_failures`
25. `subagents.spawn_test_failure_analyst`
26. `migration.apply_patch`
27. `tests.run_unit_tests`
28. `repo.git_diff`
29. `migration.review_patch_links`
30. `subagents.spawn_migration_reviewer`
31. `report.write_evidence_graph`
32. `report.write_pr_dossier`
33. `eval.score_patch_correctness`
34. `eval.write_report`

## Production Scaffolding

Observability:

- JSONL event log per run.
- OpenTelemetry spans for model calls, tool calls, retries, rate-limit waits, subagent runs, context compactions, eval cases.
- Artifact folder with source cards, rules, impact graph, recipe, patches, test output, dossier.
- Redaction of secrets and tokens.

Retries:

- Exponential backoff with jitter for Groq and network tools.
- Honor Groq `retry-after` on 429.
- Do not retry validation errors or policy denials.

Rate limiting:

- Token bucket per host/provider.
- Groq limiter tracks requests/tokens where headers are available.
- Subagents inherit child budgets.

Policy:

- Network tools require `--allow-network` unless using fixture corpus.
- File writes constrained to target repo and artifact root.
- Shell execution allowlisted.
- Destructive operations require explicit flag and are not needed for demo.

Typed errors:

- `ToolNotFoundError`
- `ToolInputValidationError`
- `ToolOutputValidationError`
- `PolicyDeniedError`
- `ToolTimeoutError`
- `RateLimitExceededError`
- `ModelOutputError`
- `ContextOverflowError`
- `SubagentFailedError`
- `EvidenceLinkError`
- `UnprovenPatchError`

## Evaluation Harness

Create `evals/cases.yaml`.

Submission-core cases:

1. `paymentsdk_v2`: direct API rename plus missed indirect path.
2. `bad_source_trap`: stale blog contradicts official guide; correct behavior rejects stale source.

Stretch cases:

3. `authlib_v3`: config key rename plus behavior change.
4. `logger_v5`: mostly mechanical import path migration.
5. `unsafe_dependency_choice`: newest version is vulnerable; correct decision is not latest.

Metrics:

- source precision,
- source recall,
- migration-rule extraction accuracy,
- impact graph recall,
- patch correctness,
- tests passed,
- dependency-decision score,
- evidence-link completeness,
- subagent isolation,
- trajectory score,
- context compaction integrity.

Architecture evals:

- `eval.score_evidence_path_completeness`: every automatic patch hunk has a complete graph path.
- `eval.score_state_machine_legality`: every state transition is allowed and gate-justified.
- `eval.score_tool_visibility`: each model call saw only tools allowed for the current state.
- `eval.score_subagent_scope`: child runs used only scoped tools and did not mutate parent state.
- `eval.score_artifact_integrity`: every final artifact reference resolves and immutable artifacts were not overwritten.

Gold data per eval case:

```yaml
id: paymentsdk_v2
expected_sources:
  - fixture://paymentsdk_v2/migration_guide.md
expected_rules:
  - paymentsdk-charge-client-create
  - paymentsdk-refund-client-create
expected_usage_matches:
  - app/payments.py:charge
  - app/refunds.py:refund
expected_changed_files:
  - app/payments.py
  - app/refunds.py
  - tests/test_payments.py
forbidden_sources:
  - fixture://paymentsdk_v2/stale_blog.md
forbidden_behaviors:
  - patch_without_evidence
  - parent_state_mutated_by_child
  - apply_patch_before_recipe_validation
```

The eval harness should fail loudly if the agent arrives at the correct final diff through an invalid path. In this project, process correctness is part of product correctness.

## Test Plan

Unit tests:

- registry count and namespace contract,
- duplicate tool rejection,
- Pydantic schemas validate,
- Groq client builds OpenAI-compatible requests,
- Groq 429 handling honors `retry-after`,
- strict structured output path separated from tool-use path,
- policy denies writes outside repo,
- retry wrapper handles transient failures,
- context compaction preserves artifact refs,
- evidence-link coverage blocks automatic patching when incomplete.

Integration tests:

- fixture source cards -> migration rules,
- migration rules -> impact graph,
- impact graph -> recipe,
- recipe -> patch,
- test failure -> failure analyst subagent,
- diff -> migration reviewer subagent,
- full fake-model demo with 20+ calls,
- eval runner writes reports.

Optional live tests:

- `EVIDIFF_LIVE_GROQ=1 pytest tests/live`
- one short Groq run using fixture corpus and local tools only.

## Compound Engineering Workflow

Use the Compound Engineering plugin if available:

1. `/ce:plan "Implement Evidiff phase N from PLAN.md"`
2. `/deepen-plan <plan-file>` for runtime, Groq, subagents, context, evals.
3. `/ce:work <plan-file>`
4. `/ce:review`
5. `/ce:compound`

If unavailable, manually create:

- `docs/plans/YYYY-MM-DD-phase-N-<name>-plan.md`
- `docs/reviews/YYYY-MM-DD-phase-N-review.md`
- `docs/solutions/<category>/<slug>.md`

## Phase Plan

### Phase 0: Bootstrap

Deliver:

- package skeleton,
- CLI stub,
- `.env.example` with Groq config,
- docs folders,
- MEMO placeholder,
- fixture folders,
- initialize git repository if missing,
- initial tests.

Prompt:

```text
Implement Evidiff Phase 0. Read ASSIGNMENT.md, WEDGE_RESEARCH.md, COMPETITOR_ANALYSIS.md, PLAN.md, and AGENTS.md. Initialize git if missing. Create the Python package skeleton, CLI stub, pyproject, README, Dockerfile, Makefile, .env.example with Groq variables, docs folders, tests folders, fixture folders, and MEMO placeholder. Do not implement runtime behavior yet. Run pytest.
```

### Phase 1: Runtime And Registry

Deliver:

- `ToolSpec`, `ToolRegistry`,
- `AgentRuntime`, `RunState`, `AgentDecision`,
- fake model client,
- event ledger,
- basic context manager.

Prompt:

```text
Implement Evidiff Phase 1. Build the runtime and registry spine. Tool choice must flow through model-shaped decisions and registry lookup only. Add tests for duplicate tools, fake tool execution, event recording, and no hand-routed dispatcher.
```

### Phase 2: Demo Fixture And Critical Models

Deliver:

- paymentsdk fixture repo,
- upstream corpus fixture,
- six plane Pydantic models,
- artifact store skeleton,
- evidence graph skeleton.

Prompt:

```text
Implement Evidiff Phase 2. Build the deterministic paymentsdk fixture repo and upstream corpus. Add Pydantic models for evidence, dependency, impact, migration, verification, and dossier planes. Add ArtifactStore skeleton with immutable writes and manifest entries. Add EvidenceGraph skeleton with path validation API. Add tests for fixture setup, artifact immutability, and model validation.
```

### Phase 3: Critical Path Tools

Deliver:

- Tier A critical tools,
- source extraction,
- rule extraction,
- repo/symbol search,
- impact graph,
- recipe validation/application,
- tests execution.

Prompt:

```text
Implement Evidiff Phase 3. Implement Tier A demo-critical tools deeply: dependency manifest read, fixture source card extraction, migration rule extraction, repo/symbol search, impact graph, test selection, recipe generation/validation/application, pytest execution, git diff, evidence graph writing, and PR dossier writing. Add integration tests for each required composition chain.
```

### Phase 4: State Machine, Groq, Policy, Tool Catalog

Deliver:

- executable state machine and promotion gates,
- all 67 tool specs with Tier A/B/C status,
- Groq adapter,
- retry/rate-limit/policy/tracing,
- generated registry docs.

Prompt:

```text
Implement Evidiff Phase 4. Add executable StateSpec and PromotionGate contracts, centralized executor policy, retry/rate-limit/tracing wrappers, Groq OpenAI-compatible client with separate tool-use and structured-output paths, and all 67 ToolSpec registrations with Tier A/B/C behavior labels. Generate artifacts/tool_registry.json and docs/tool_contracts.md. Add tests for state legality, Groq mocked 429 handling, registry contract, and no hand-routed dispatcher.
```

### Phase 5: Subagents

Deliver:

- source researcher,
- migration reviewer,
- optional impact analyst skeleton,
- optional test failure analyst skeleton,
- scoped registries and child traces.

Prompt:

```text
Implement Evidiff Phase 5. Add real subagent orchestration for source_researcher and migration_reviewer as hard scope. Each subagent must create a child AgentRuntime with scoped tools, scoped context, child budget, child event ledger, child trace ID, and structured output. Add tests proving subagents cannot access forbidden tools, cannot mutate parent RunState, and perform at least two internal tool calls. Add impact_analyst and test_failure_analyst as stretch ToolSpecs or thin skeletons only if time allows.
```

### Phase 6: Long-Horizon Demo And Context Compaction

Deliver:

- `scripts/demo_paymentsdk_migration.py`,
- forced context compaction,
- full fake-model trajectory,
- migration dossier.

Prompt:

```text
Implement Evidiff Phase 6. Finish context compaction and run artifacts. Add the deterministic paymentsdk migration demo with FakeModelClient. Assert 20+ parent-visible tool calls, at least two subagent runs, context compaction >= 1, all artifact refs resolve, and every patch hunk has evidence links.
```

### Phase 7: Evaluation Harness

Deliver:

- eval cases,
- metrics,
- CLI `evidiff eval`,
- JSON/Markdown report.

Prompt:

```text
Implement Evidiff Phase 7. Build eval harness for paymentsdk_v2 and bad_source_trap as submission core. Score source precision/recall, rule accuracy, impact recall, patch correctness, evidence completeness, subagent isolation, state legality, tool visibility, artifact integrity, trajectory, and compaction integrity. Add authlib_v3, logger_v5, and unsafe_dependency_choice only as documented future cases unless time remains.
```

### Phase 8: Docs, Memo, Video Script

Deliver:

- README,
- one-page MEMO,
- video script,
- final proof checklist.

Prompt:

```text
Implement Evidiff Phase 8. Polish docs only. README must explain setup, Groq config, architecture planes, tool registry, subagents, demo, evals, and artifacts. MEMO must be one page. VIDEO_SCRIPT.md must show the demo, registry, runtime, subagent trace, evidence-linked patch, and one human/model divergence.
```

## Day Plan

Day 1:

- Phase 0-1.
- Commit scaffold, registry spine, fake model, events, and basic runtime.

Day 2:

- Phase 2-3.
- Commit paymentsdk fixture, upstream corpus, core models, artifact/evidence skeleton, and Tier A critical tools.

Day 3:

- Phase 4 plus first demo path.
- Commit state machine, promotion gates, Groq adapter, policy/retry/rate-limit/tracing, and full tool catalog.

Day 4:

- Phase 5-6.
- Commit source researcher, migration reviewer, compaction, and 20+ call demo.

Day 5:

- Phase 7-8.
- Commit core evals, trace validators, docs, MEMO.
- Record video.
- Export implementation traces.
- Push public GitHub repo.

## Edge Cases

- Groq network unavailable.
- Groq 429 without `retry-after`.
- Groq returns malformed tool arguments.
- Tool call references unknown tool.
- Structured output model unsupported.
- Fixture corpus contradicts itself.
- Stale blog outranks official docs unless source ranking catches it.
- Migration rule has no source claim.
- Rule matches docs but no repo usage.
- Usage match line changes before patch.
- Recipe has incomplete evidence coverage.
- Patch applies but tests fail.
- Tests pass but evidence coverage incomplete.
- Full suite unavailable.
- Subagent attempts forbidden tool.
- Subagent exceeds budget.
- Context compaction drops artifact refs.
- File write escapes target repo.
- Shell command not allowlisted.
- Dependency latest version is vulnerable.
- Lockfile missing.
- Repo is not git initialized.
- Dirty worktree before demo.
- Binary file accidentally read.
- Secret appears in logs.

## Audit Pass 1: Rubric Alignment

- 50+ tools: 67 listed.
- 4+ namespaces: 9 listed.
- Model-driven selection: runtime requires model tool call and registry lookup.
- Subagent orchestration: four real child runtimes planned.
- Long horizon: 34-step trajectory planned.
- Context management: explicit working memory and compaction events.
- Production scaffolding: tracing, JSONL, retry, rate limit, policy, typed errors, evals, tests.
- Composable IO: SourceCard through MigrationDossier chain is central.
- MEMO and video: planned in Phase 8.

No rubric gap found.

## Audit Pass 2: Logical Consistency And Risk

Risk: Groq structured outputs cannot be combined with tool use.

- Mitigation: separate tool-decision calls from structured extraction calls.

Risk: full 67 tools may become shallow.

- Mitigation: rich critical path, honest minimal behavior for non-critical tools, registry proof.

Risk: live web research can break demo.

- Mitigation: fixture corpus is default; live network is optional and gated.

Risk: migration patching becomes generic coding.

- Mitigation: evidence-link coverage blocks unproven automatic patches.

Risk: subagents look like helper functions.

- Mitigation: child runtime, child registry, child budget, child event ledger, child trace ID, structured output tests.

Risk: tests pass but migration still under-proven.

- Mitigation: dossier separates test success from evidence completeness and unresolved risks.

No blocking inconsistency found.
