# Competitor Analysis: Evidiff Architecture Grounding

Date: 2026-06-03

## Executive Verdict

Evidiff is worth building only if it is architected as an **evidence-locked migration system**, not a generic coding agent with web search.

The strongest open-source competitors each have a durable intermediate representation:

- Renovate has package managers, datasources, versioning, update plans, and PR generation.
- Dependabot Core has package-manager-specific file fetchers, parsers, update checkers, file updaters, and metadata finders.
- OpenRewrite has composable recipes over lossless semantic trees.
- GritQL has declarative code patterns and transformations over parsed syntax.
- Aider has repository maps and disciplined edit formats.
- SWE-agent has an Agent-Computer Interface and controlled command/edit tools.
- OpenHands has sandboxed execution, event streams, and agent runtime abstractions.
- Open Deep Research has a supervisor/researcher split for iterative evidence gathering.

Evidiff should not try to beat any one of them directly. Its wedge is the missing bridge:

```text
source evidence -> migration rule -> repository impact -> transformation recipe -> patch hunk -> verification evidence
```

## Live Repo Snapshot

Collected with GitHub CLI on 2026-06-03.

| Repo | What it is | Stars | Main language | Why it matters |
| --- | --- | ---: | --- | --- |
| `renovatebot/renovate` | Cross-platform dependency automation | 21,674 | TypeScript | Best model for ecosystem adapters and dependency update orchestration |
| `dependabot/dependabot-core` | Dependabot update PR core | 5,606 | Ruby | Best model for package-manager file fetch/parse/check/update boundaries |
| `openrewrite/rewrite` | Automated mass refactoring | 3,523 | Java | Best model for recipe-driven migrations and safe structured rewriting |
| `biomejs/gritql` | Search/lint/modify code query language | 4,518 | Rust | Best model for declarative patterns and codemod ergonomics |
| `OpenHands/OpenHands` | AI-driven development agent | 75,719 | Python | Best model for sandboxed software-agent runtime and evented execution |
| `SWE-agent/SWE-agent` | Issue-to-patch software engineering agent | 19,407 | Python | Best model for tool-centric Agent-Computer Interface |
| `Aider-AI/aider` | Terminal AI pair programmer | 45,722 | Python | Best model for practical repo maps and edit application loops |
| `langchain-ai/open_deep_research` | Open deep research agent | 11,564 | Python | Best model for supervisor/researcher decomposition |

## What Each Competitor Does Better

### Renovate

What it does better:

- Ecosystem breadth.
- Package manager detection.
- Datasource/versioning separation.
- Update grouping, scheduling, automerge policy, config presets.
- Operational maturity around PR automation.

Architectural lesson:

- Evidiff needs adapter contracts, not one-off dependency logic.

Borrow:

```python
class DependencyManager(Protocol):
    name: str
    def detect(root: Path) -> DetectionResult: ...
    def read_manifest(root: Path) -> Manifest: ...
    def read_lockfile(root: Path) -> Lockfile | None: ...
    def update_requirement(manifest: Manifest, dep: str, target: Version) -> ManifestPatch: ...
```

Do not compete on:

- Ecosystem breadth in five days.
- Hosted PR operations.
- Enterprise config surface.

### Dependabot Core

What it does better:

- Clean package-manager component boundaries.
- File fetcher/parser/update-checker/file-updater split.
- Security/update workflows grounded in manifests and lockfiles.
- Metadata generation for PRs.

Architectural lesson:

- Evidiff should separate "understand current dependency state" from "research upstream change" from "edit files."

Borrow:

```text
FileFetcher -> ManifestParser -> UpdateCandidate -> UpstreamResearch -> ImpactAnalysis -> FileUpdater
```

Do not compete on:

- Full security advisory ecosystem.
- Native support for every package manager.

### OpenRewrite

What it does better:

- Safe, repeatable, recipe-driven refactoring.
- Format-preserving structured code transformations.
- Composable recipes.
- Strong "before/after" migration story.

Architectural lesson:

- Evidiff should produce migration recipes as first-class artifacts before patching.

Borrow:

```python
class MigrationRecipe(BaseModel):
    id: str
    dependency: str
    from_version: str
    to_version: str
    rules: list[MigrationRule]
    search_patterns: list[SearchPattern]
    replacements: list[ReplacementStrategy]
    evidence_links: list[EvidenceLink]
    safety_constraints: list[str]
```

Do not compete on:

- Full lossless semantic tree implementation.
- Large Java ecosystem recipe library.

Five-day compromise:

- Use Python `ast`, TypeScript heuristic parsing, `rg`, and unified patches.
- Preserve formatting with minimal patches and formatters.
- Make the recipe artifact strong even if transformation engine is small.

### GritQL

What it does better:

- Declarative matching and rewriting.
- Tree-sitter-backed cross-language syntax awareness.
- Good ergonomics for codemods and code search.

Architectural lesson:

- Evidiff should avoid ad hoc string replacement and expose a small declarative matching layer.

Borrow:

```yaml
rules:
  - id: paymentsdk-charge-to-client-create
    language: python
    match:
      import: paymentsdk
      call: paymentsdk.charge
    replace:
      template: client.charges.create(...)
    evidence: source-card-001
```

Do not compete on:

- General-purpose query language.
- Complete AST rewrite engine.

### Aider

What it does better:

- Practical edit loop.
- Repo map for giving the model useful context without dumping everything.
- Strong CLI ergonomics.
- Battle-tested patch application behavior.

Architectural lesson:

- Evidiff needs an impact map, not a whole-repo context dump.

Borrow:

```text
RepositoryMap + DependencyUsageGraph + EvidenceGraph = context given to model
```

Do not compete on:

- General interactive pair programming.

### SWE-agent

What it does better:

- Agent-Computer Interface: specific file navigation/edit/command tools.
- Strong benchmark orientation.
- Realistic issue-to-fix workflows.

Architectural lesson:

- Evidiff tools should be designed as an interface for migration work, not generic shell access.

Borrow:

- Narrow tool surface.
- Explicit observation/action event loop.
- Command timeout and error capture.
- Benchmark fixture cases.

Do not compete on:

- Solving arbitrary GitHub issues.

### OpenHands

What it does better:

- Sandboxed execution.
- Event streams.
- Multi-agent/software-agent runtime structure.
- Rich developer workflow surface.

Architectural lesson:

- Evidiff should make event sourcing and sandbox boundaries visible from day one.

Borrow:

```text
events.jsonl
artifacts/
child-runs/
tool-call spans
sandbox policy
```

Do not compete on:

- Full IDE/browser/runtime product.

### Open Deep Research

What it does better:

- Clear separation of supervisor and researcher roles.
- Iterative query generation and evidence gathering.
- Report synthesis from gathered sources.

Architectural lesson:

- Evidiff's research phase should run through a source researcher subagent with scoped network tools, not let the parent mix web research and patching in one loop.

Borrow:

- Research subagent.
- Source cards.
- Authority/recency filtering.

Do not compete on:

- General-purpose web research.

## Strong Evidiff Architecture

Build six planes. Each plane has typed inputs and outputs.

### 1. Evidence Plane

Purpose:

- Gather and normalize upstream evidence.

Core models:

```python
class SourceCard(BaseModel):
    id: str
    url: str
    title: str
    source_type: Literal["official_docs", "release_notes", "changelog", "advisory", "issue", "example", "blog"]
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

Rule:

- No migration rule may exist without at least one `MigrationClaim`.

### 2. Rule Plane

Purpose:

- Convert messy source claims into structured migration rules.

Core model:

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

Rule:

- If confidence is low, the agent can inspect and report but should not patch automatically.

### 3. Repository Intelligence Plane

Purpose:

- Map rules to actual repo usage.

Core models:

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

Rule:

- Patch plans must reference `UsageMatch` IDs, not just file names.

### 4. Transformation Plane

Purpose:

- Generate and apply migration recipes.

Core model:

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

Rule:

- `evidence_link_coverage` must be 1.0 for automatic patching in demo cases.

### 5. Verification Plane

Purpose:

- Prove or reject the patch.

Core model:

```python
class VerificationReport(BaseModel):
    selected_tests: list[TestTarget]
    commands_run: list[CommandResult]
    static_checks: list[StaticCheckResult]
    failures: list[TestFailure]
    passed: bool
    coverage_notes: list[str]
```

Rule:

- Final dossier must distinguish "tests passed" from "migration proven." Passing tests alone is insufficient.

### 6. Dossier Plane

Purpose:

- Produce a reviewer-facing artifact.

Core model:

```python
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

Rule:

- Every changed file must have at least one `PatchHunkEvidence` linking source -> rule -> usage -> test/verification.

## Subagent Architecture

Use subagents for role isolation, not theater.

### Source Researcher

Scoped registry:

- `research.search_web`
- `research.fetch_url`
- `research.fetch_release_notes`
- `research.fetch_changelog`
- `research.rank_sources`
- `research.extract_source_cards`

Cannot:

- Read repo source files.
- Apply patches.
- Run tests.

Why:

- Prevents repo assumptions from biasing source interpretation.

### Impact Analyst

Scoped registry:

- `repo.search_text`
- `symbols.find_imports`
- `symbols.find_call_sites`
- `dependency.read_manifest`
- `migration.build_impact_graph`

Cannot:

- Use network.
- Apply patches.

Why:

- Forces separation between external claims and internal impact.

### Migration Reviewer

Scoped registry:

- `repo.git_diff`
- `report.read_evidence_graph`
- `migration.review_patch_links`
- `tests.read_report`

Cannot:

- Edit files.

Why:

- Ensures review checks evidence coverage, not just syntax.

### Test Failure Analyst

Scoped registry:

- `tests.read_report`
- `repo.read_files`
- `symbols.find_call_sites`

Cannot:

- Use network.
- Apply patches by default.

Why:

- Keeps failure diagnosis separate from patch generation.

## Concrete Tool Registry Strategy

Use adapters plus generated registry specs.

```text
tools/
  research/
  dependency/
  repo/
  symbols/
  migration/
  tests/
  report/
  eval/
  subagents/
```

Each tool module exports:

```python
TOOLS: list[ToolSpec]
```

Startup loads modules and validates:

- unique fully qualified names,
- namespace count,
- input/output models,
- risk labels,
- composition hints,
- timeout/retry policy.

Generate:

- `artifacts/tool_registry.json`
- `artifacts/tool_registry.md`
- `docs/tool_contracts.md`

## Demo Architecture

MVP should not rely on the live internet.

Use:

- fixture upstream docs,
- fixture GitHub issue/export JSON,
- fixture package metadata,
- fixture repo,
- deterministic fake-model script.

Optional live path:

- `--allow-network` searches official docs and GitHub.

This avoids demo flakiness while still proving the architecture supports real research.

## What We Should Do Better Than Competitors

1. Better than Renovate/Dependabot:
   - Explain which breaking changes matter to this repository and why.
   - Produce evidence-linked patch plans, not only version PRs.

2. Better than OpenRewrite/Grit in this narrow setting:
   - Infer repo-specific recipes from upstream research instead of requiring pre-authored recipes.
   - Preserve citations through transformation.

3. Better than generic coding agents:
   - Refuse unproven edits.
   - Make every hunk auditable.
   - Separate source research, impact analysis, and patch review into scoped subagents.

4. Better than deep research agents:
   - Do not stop at a report.
   - Apply and verify migration patches.

5. Better than benchmark-only systems:
   - Produce a practical PR dossier that a human engineer can review.

## Build Priority

The critical path is:

1. Registry and runtime.
2. Evidence/source models.
3. Fixture upstream corpus.
4. Fixture repo.
5. Migration-rule extraction.
6. Usage/impact graph.
7. Recipe and patch application.
8. Test run and failure analysis.
9. Subagent review.
10. Dossier.

Everything else is support.
