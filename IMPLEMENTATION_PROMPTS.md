# Evidiff Implementation Prompts And Regression Strategy

Date: 2026-06-03

Use this file to hand work to weaker or cheaper LLMs phase by phase. The goal is not to ask a weaker model to "be smart"; the goal is to give it narrow ownership, strong acceptance criteria, and regression checks that catch drift.

Canonical context files:

1. `ASSIGNMENT.md`
2. `PLAN.md`
3. `AGENTS.md`
4. `WEDGE_RESEARCH.md`
5. `COMPETITOR_ANALYSIS.md`
6. `IMPLEMENTATION_PROMPTS.md`

## Research Grounding

Modern agent regression testing should check the execution path, not only the final answer.

Research and tooling signals:

- OpenAI evaluation guidance emphasizes tool-call correctness, argument precision, and regression benchmarks for production systems. Source: https://platform.openai.com/docs/guides/evaluation-best-practices
- LangSmith describes agent evaluation as trajectory-aware: capture steps, tool calls, and reasoning path, then run evals on PRs or recurring workflows. Source: https://www.langchain.com/evaluation
- Structural testing research for LLM agents uses OpenTelemetry-like traces, mocked LLM behavior, and automated assertions over trajectories. Source: https://arxiv.org/abs/2601.18827
- TRAJECT-Bench argues tool-using agents need fine-grained trajectory metrics, not only outcome checks. Source: https://arxiv.org/abs/2510.04550
- AgentAssay proposes regression testing for nondeterministic agent workflows with trace-first offline analysis, mutation testing, and statistical gates. Source: https://arxiv.org/abs/2603.02601
- Agent eval tools such as EvalView, VRUNAI, Armature, and AgentClash converge on the same pattern: record tool calls, parameters, sequence, output, cost/latency, and diff against baselines. Sources: https://evalview.com/, https://www.vrunai.com/, https://www.tryarmature.com/, https://www.agentclash.dev/

Implication for Evidiff:

- Unit tests validate contracts.
- Integration tests validate composition.
- Golden traces validate tool sequence and state transitions.
- Architecture evals validate the evidence graph, artifact integrity, subagent scope, and promotion gates.
- Fault tests validate recovery from Groq/network/tool failures.

## Global Worker Preamble

Paste this before any phase prompt.

```text
You are implementing Evidiff in /Users/Hetansh/Github/internship-agentic.

Read these files before editing:
- ASSIGNMENT.md
- PLAN.md
- AGENTS.md
- IMPLEMENTATION_PROMPTS.md
- WEDGE_RESEARCH.md
- COMPETITOR_ANALYSIS.md

You are not alone in the codebase. Do not revert or overwrite unrelated edits. Keep your work scoped to the phase and files named in the prompt.

Non-negotiable project invariants:
- Use Groq as the live LLM provider, but tests and the main demo must be deterministic via FakeModelClient.
- Do not build a generic coding agent or generic research assistant.
- Tool choice must be model-shaped: AgentDecision or Groq local tool-call output resolved through ToolRegistry.
- Do not implement a giant conditional dispatcher for domain tools.
- The runtime owns state transitions and promotion gates.
- No automatic patch may be applied unless the evidence graph proves source -> claim -> rule -> usage -> patch plan -> patch hunk -> verification.
- Subagents must be real child runtimes with scoped registries, child event ledgers, child budgets, and structured outputs.
- All file/network/shell/patch/artifact writes go through the executor policy layer.
- Every new behavior needs tests.

At the end, report:
- files changed,
- tests added,
- tests run,
- known gaps,
- suggested commit message.
```

## Phase 0 Prompt: Bootstrap

```text
Implement Evidiff Phase 0 only.

Scope:
- Initialize git if missing.
- Create Python package skeleton under src/evidiff.
- Add pyproject.toml, README.md, .env.example, .gitignore, Dockerfile, Makefile.
- Create docs/plans, docs/reviews, docs/solutions.
- Create tests/unit, tests/integration, tests/fixtures/shop_app, tests/fixtures/upstream/paymentsdk_v2, tests/fixtures/scripts.
- Add MEMO.md placeholder.
- Add CLI stub with `evidiff --help`.
- Add minimal pytest setup.

Do not implement runtime behavior yet.

Tests required:
- `python -m pytest` passes.
- CLI import/help smoke test.
- package import smoke test.

Regression audit:
- Check that the repository is a git repo after the phase.
- Check no raw prompt/chat text was added.
- Check .env.example contains Groq variable names but no secrets.
```

## Phase 1 Prompt: Runtime And Registry Spine

```text
Implement Evidiff Phase 1 only.

Own files:
- src/evidiff/runtime/registry.py
- src/evidiff/runtime/events.py
- src/evidiff/runtime/agent.py
- src/evidiff/runtime/model_client.py
- src/evidiff/runtime/errors.py
- tests/unit/test_registry.py
- tests/unit/test_agent_runtime.py

Build:
- ToolSpec with fields from PLAN.md.
- ToolRegistry with duplicate detection and namespace grouping.
- AgentDecision model.
- FakeModelClient that emits the same decision shape as Groq tool calls.
- basic AgentRuntime loop that executes model-selected tools by registry lookup.
- event models for model calls, tool calls, tool results, errors, and final result.

Do not implement Groq yet.
Do not implement real domain tools yet.
Do not add hand-routed dispatch logic.

Tests required:
- duplicate tool names fail startup.
- fake tool executes only through registry lookup.
- unknown tool name raises typed error.
- invalid tool args raise typed validation error.
- every executed tool has a preceding model-shaped decision event.
- no namespace/task conditional router is introduced.

Regression audit:
- Search code for suspicious dispatch patterns such as `if tool_name ==`, `if namespace ==`, or phase-specific direct tool calls.
- Confirm ToolSpec includes side_effect, risk_level, idempotency, timeout, retry policy, visible_in_states, output_artifact_types, and composes_with.
```

## Phase 2 Prompt: Fixtures, Models, Artifact Store, Evidence Graph

```text
Implement Evidiff Phase 2 only.

Own files:
- src/evidiff/models/*.py
- src/evidiff/runtime/artifacts.py
- src/evidiff/runtime/evidence_graph.py
- tests/fixtures/shop_app/**
- tests/fixtures/upstream/paymentsdk_v2/**
- tests/unit/test_models.py
- tests/unit/test_artifacts.py
- tests/unit/test_evidence_graph.py
- tests/integration/test_fixture_setup.py

Build:
- Pydantic models for SourceCard, MigrationClaim, MigrationRule, UsageMatch, ImpactGraph, PatchHunkPlan, MigrationRecipe, VerificationReport, PatchHunkEvidence, MigrationDossier.
- ArtifactStore with immutable writes, manifest, schema version, content hash, atomic write/rename, artifact reference resolution.
- EvidenceGraph with typed nodes and edges, stable IDs, add/find APIs, and path validation for source -> claim -> rule -> usage -> patch plan -> patch hunk -> verification.
- paymentsdk fixture Python app.
- fixture upstream corpus: migration_guide.md, release_notes.md, changelog.md, advisory.json, stale_blog.md.

Tests required:
- artifact cannot be overwritten.
- artifact IDs resolve.
- symlink/path escape attempts are rejected.
- evidence graph rejects patch hunk without complete evidence path.
- fixture repo has old paymentsdk usage and runnable tests.
- source cards and migration rules validate.

Regression audit:
- Confirm MigrationRecipe.evidence_link_coverage is never trusted from model text; it must be computed from graph paths.
- Confirm all artifact writes go through ArtifactStore.
```

## Phase 3 Prompt: Tier A Critical Tools

```text
Implement Evidiff Phase 3 only.

Own files:
- src/evidiff/tools/dependency.py
- src/evidiff/tools/research.py
- src/evidiff/tools/repo.py
- src/evidiff/tools/symbols.py
- src/evidiff/tools/migration.py
- src/evidiff/tools/tests.py
- src/evidiff/tools/report.py
- tests/integration/test_composition_chains.py
- tests/integration/test_paymentsdk_tools.py

Implement Tier A tools deeply:
- dependency.read_manifest
- dependency.read_lockfile
- dependency.locate_dependency
- research.extract_source_cards
- research.rank_sources
- migration.extract_rules
- migration.classify_breaking_changes
- repo.search_text
- repo.read_files
- repo.git_diff
- symbols.parse_python
- symbols.find_imports
- symbols.find_call_sites
- migration.build_impact_graph
- tests.detect_commands
- tests.select_impacted_tests
- tests.run_unit_tests
- tests.analyze_failures
- migration.generate_recipe
- migration.validate_recipe
- migration.apply_recipe
- migration.apply_patch
- migration.review_patch_links
- report.write_evidence_graph
- report.write_pr_dossier

Do not implement all 67 tools deeply.

Tests required:
- source cards -> migration rules.
- migration rules -> search -> call sites -> impact graph.
- impact graph -> selected tests.
- recipe validates only when evidence coverage is complete.
- patch application changes only allowed repo files.
- test command execution captures stdout/stderr/status.
- dossier contains links to source, rule, usage, patch, verification.

Regression audit:
- Run full tests.
- Inspect generated diff in fixture repo.
- Confirm no patch is applied before recipe validation.
- Confirm stale_blog.md is rejected or downranked in source ranking.
```

## Phase 4 Prompt: State Machine, Groq, Policy, Full Tool Catalog

```text
Implement Evidiff Phase 4 only.

Own files:
- src/evidiff/runtime/state_machine.py
- src/evidiff/runtime/executor.py
- src/evidiff/runtime/policy.py
- src/evidiff/runtime/retry.py
- src/evidiff/runtime/rate_limit.py
- src/evidiff/runtime/tracing.py
- src/evidiff/runtime/model_client.py
- src/evidiff/tools/*.py
- docs/tool_contracts.md
- tests/unit/test_state_machine.py
- tests/unit/test_policy.py
- tests/unit/test_groq_client.py
- tests/unit/test_tool_catalog.py

Build:
- StateSpec and PromotionGateResult.
- executable state machine and promotion gates from PLAN.md.
- centralized executor ordering:
  schema validation -> state visibility -> policy -> rate limit -> trace -> retry if safe -> tool -> output validation -> artifact write -> event append.
- GroqModelClient with OpenAI-compatible base URL.
- separate code paths for Groq local tool calling and strict structured output.
- Groq mocked tests for 429 retry-after and malformed tool call handling.
- all 67 ToolSpecs with Tier A/B/C labels.
- generate artifacts/tool_registry.json and docs/tool_contracts.md.

Tests required:
- illegal state transition fails.
- model cannot execute a tool not visible in current state.
- policy denies path escapes and disallowed shell/network.
- Groq structured outputs are not combined with tool use in one request.
- Groq 429 honors retry-after.
- registry has 50+ tools and 4+ namespaces.
- Tier C tools return structured unsupported_in_demo result, not crashes.

Regression audit:
- Replay a short fake run and assert every tool execution has a model decision event.
- Search for direct tool calls bypassing executor.
- Search for file writes outside ArtifactStore/policy paths.
```

## Phase 5 Prompt: Real Subagents

```text
Implement Evidiff Phase 5 only.

Hard-scope subagents:
- subagents.spawn_source_researcher
- subagents.spawn_migration_reviewer

Stretch only if core passes:
- subagents.spawn_impact_analyst
- subagents.spawn_test_failure_analyst

Own files:
- src/evidiff/runtime/subagents.py
- src/evidiff/tools/subagents.py
- tests/integration/test_subagents.py

Build:
- SubagentEnvelope.
- child AgentRuntime creation.
- child run ID and parent run ID.
- child artifact folder and events.jsonl.
- child registry snapshot.
- scoped context passed by artifact IDs.
- scoped tool registry.
- child budget.
- typed child result.
- parent ingestion as accepted/rejected/deferred.

Tests required:
- source researcher has source tools and cannot read repo files.
- migration reviewer has diff/evidence/report tools and cannot patch.
- child cannot mutate parent RunState.
- child uses at least two internal tool calls.
- child result is persisted as artifact and ingested by parent.
- subagent recursion disabled by default.

Regression audit:
- Inspect child events.jsonl and registry snapshot.
- Confirm denied tool attempts produce typed policy errors.
```

## Phase 6 Prompt: Long-Horizon Demo And Context Compaction

```text
Implement Evidiff Phase 6 only.

Own files:
- src/evidiff/runtime/context.py
- src/evidiff/demo/scripted_runs.py
- scripts/demo_paymentsdk_migration.py
- tests/integration/test_long_horizon_demo.py

Build:
- WorkingMemory model.
- context compaction with artifact refs preserved.
- deterministic FakeModelClient script for paymentsdk_v2 migration.
- long-horizon demo command/script.
- migration dossier artifact.
- trace export for demo run.

Tests required:
- demo has >= 20 parent-visible tool calls.
- demo has at least two subagent runs.
- at least one context.compacted event occurs.
- every post-compaction artifact ref resolves.
- every patch hunk has complete evidence graph path.
- state transitions are legal.
- no patch before validated recipe.
- dossier exists and includes risk category.

Regression audit:
- Save a golden trace summary for the demo:
  state sequence,
  executed tool names,
  subagent names,
  artifact types,
  final dossier path.
- Future runs may vary in nonessential IDs/timestamps but must preserve state/tool/evidence invariants.
```

## Phase 7 Prompt: Evaluation Harness

```text
Implement Evidiff Phase 7 only.

Submission-core evals:
- paymentsdk_v2
- bad_source_trap

Own files:
- src/evidiff/evaluators/*.py
- src/evidiff/tools/eval.py
- evals/cases.yaml
- evals/README.md
- tests/integration/test_eval_runner.py

Build:
- eval case loader.
- eval runner.
- JSON and Markdown report writer.
- trace validators:
  - evidence path completeness,
  - state machine legality,
  - tool visibility,
  - subagent scope,
  - artifact integrity,
  - trajectory shape.
- source-ranking eval for bad_source_trap.

Tests required:
- paymentsdk_v2 eval passes on golden fake-model demo.
- bad_source_trap rejects stale blog as authoritative source.
- eval fails if patch is applied before recipe validation.
- eval fails if child subagent uses forbidden tool.
- eval fails if dossier references missing artifact.
- eval fails if final diff is correct but evidence path is incomplete.

Regression audit:
- Promote every found bug in demo/eval into a permanent regression test.
- Keep eval outputs deterministic except timestamps/run IDs.
```

## Phase 8 Prompt: Docs, MEMO, Video Script

```text
Implement Evidiff Phase 8 only.

Own files:
- README.md
- MEMO.md
- docs/VIDEO_SCRIPT.md
- docs/tool_contracts.md if needed

Build:
- README with setup, Groq config, deterministic demo command, live Groq smoke command, architecture overview, evidence graph, subagents, evals, and artifacts.
- one-page MEMO.md:
  - what was built,
  - what was cut,
  - what more time would address,
  - one defensible design decision.
- 3-5 minute video script:
  - run demo,
  - show 50+ tool registry,
  - show state machine/gates,
  - show subagent child trace,
  - show evidence-linked patch,
  - show eval report,
  - explain human/model divergence.

Tests required:
- README commands are accurate.
- MEMO is one page or close.
- docs mention Tier A/B/C honestly.

Regression audit:
- Fresh clone path is plausible.
- No secrets in docs or traces.
- Submission checklist is complete.
```

## Regression Test Checklist

Every phase must leave tests behind. Do not accept implementation without regression coverage.

Core contract tests:

- registry count and namespace count,
- no duplicate tools,
- no direct dispatcher,
- all tool schemas validate,
- all tool outputs validate,
- state transitions legal,
- gates enforce required artifacts,
- policy denies path escapes,
- ArtifactStore immutability,
- evidence graph path completeness,
- context compaction preserves refs,
- Groq 429 retry-after handling,
- structured-output path separate from tool-use path,
- subagent scope isolation.

Composition tests:

- source cards -> migration rules,
- migration rules -> usage matches,
- usage matches -> impact graph,
- impact graph -> recipe,
- recipe -> patch,
- patch -> verification,
- verification + graph -> dossier.

Trajectory tests:

- tool sequence contains required milestones,
- every tool came from model-shaped decision,
- visible tools matched current state,
- no patch before recipe validation,
- subagent child runs exist,
- context compaction event exists,
- final artifacts resolve.

Fault injection tests:

- malformed Groq tool call,
- Groq 429 with retry-after,
- network disabled,
- missing fixture source,
- stale source outranks unless ranking catches it,
- invalid recipe evidence coverage,
- patch path escape,
- pytest failure,
- subagent forbidden tool attempt.

Golden artifacts:

- Keep one golden run summary for `paymentsdk_v2`.
- Compare stable fields only: state sequence, tool names, artifact types, gate results, evidence path existence, final status.
- Do not compare timestamps, UUIDs, token counts, or ordering of unrelated metadata.

## Post-Phase Review Prompt

Use this after each phase.

```text
Review the just-completed phase for regressions. Do not add new features.

Check:
- Does the implementation still satisfy ASSIGNMENT.md?
- Did any tool bypass ToolRegistry or Executor?
- Did any file/network/shell/artifact write bypass policy?
- Are all new outputs Pydantic-validated?
- Are tests meaningful or only smoke tests?
- Are there regression tests for every bug fixed?
- Can a future worker understand Tier A/B/C behavior?
- Did we preserve the five-day submission core?

Run the relevant tests and report:
- failing tests,
- missing tests,
- risky shortcuts,
- exact files/lines to fix.
```

## Final Pre-Submission Audit Prompt

Use this before recording the video.

```text
Perform final Evidiff submission audit.

Required checks:
- `evidiff tools list --json` shows 50+ tools across 4+ namespaces.
- deterministic paymentsdk demo completes with >= 20 parent-visible tool calls.
- demo includes source_researcher and migration_reviewer child runs.
- context.compacted event exists.
- every automatic patch hunk has complete evidence path.
- no patch happens before validated recipe.
- eval runner writes JSON and Markdown reports.
- unit and integration tests pass.
- MEMO.md is one page and honest.
- no secrets in artifacts/traces/docs.
- git history has meaningful commits.

If any check fails, stop and fix it before video recording.
```

