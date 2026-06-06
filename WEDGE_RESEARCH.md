# Wedge Research: Repository Automation + Deep Research

Date: 2026-06-03

## Honest Recommendation

Build **Evidiff**: an autonomous upstream-change migration agent.

One-line pitch:

> Evidiff researches upstream dependency/API/spec changes, builds an evidence-backed impact graph for a target repository, generates a migration recipe, applies a minimal patch, runs focused verification, and writes a PR-ready migration dossier with citations.

This sits exactly at the intersection of the two domains the user selected:

- **Repository automation:** it reads manifests, code, tests, CI, diffs, package usage, symbols, and applies patches.
- **Deep research:** it investigates release notes, migration guides, changelogs, advisories, official docs, issue threads, and examples before touching code.

## Why This Is A Stronger Wedge

Most coding agents can make changes. Most deep research agents can produce reports. Evidiff does neither in isolation.

The core value is the closed loop:

```text
upstream change evidence -> repo impact graph -> migration recipe -> code patch -> focused verification -> PR dossier
```

That loop is useful because teams constantly defer upgrades when the change is larger than a version bump but smaller than a full migration project. Dependabot/Renovate can open PRs. Codex/Copilot/Claude can patch. OpenRewrite/Grit can apply recipes. The unresolved wedge is: **which breaking changes matter to this repository, why, where, and what proof says the patch is safe?**

Evidiff should specialize in that.

## Why Existing Tools Do Not Fully Own This

### Dependabot and Renovate

Dependabot keeps dependencies current and opens PRs for version/security updates. GitHub's docs say Dependabot checks manifests and raises PRs; the human then checks tests, changelogs, and release notes. That leaves the hardest part: interpreting breaking changes and mapping them to actual repo usage.

GitHub has now added a path to assign Dependabot alerts to AI coding agents. That validates the opportunity but also exposes the gap: GitHub says some vulnerabilities need project-wide code changes, and AI-generated fixes still require review because they can be incomplete or introduce issues.

### OpenRewrite and Moderne

OpenRewrite is excellent for repeatable automated refactoring. It uses lossless semantic trees and recipes to make minimally invasive changes while preserving formatting. That is the right inspiration for the "migration recipe" layer.

But OpenRewrite is strongest where recipes already exist or can be authored. Evidiff's wedge is earlier and broader: research the upstream change, decide whether a recipe is needed, infer the repository impact, generate a repo-specific recipe/patch, and prove it.

### GritQL

GritQL is a strong example of declarative code search and transformation. It supports large-scale migrations, custom linting, code quality improvements, and dependency upgrades. Evidiff should borrow the idea of turning evidence into repeatable transformation patterns, but it does not need to implement a full GritQL engine in five days.

### Generic coding agents

Codex, Claude Code, Copilot coding agent, Cursor, and similar agents can inspect repos, edit code, and run tests. The reason Evidiff can still be distinctive is that its runtime is not a generic coder. It has a domain-specific research and proof pipeline:

- source credibility scoring,
- release-note extraction,
- migration-rule extraction,
- repo usage impact graph,
- focused test selection,
- evidence-linked patch plan,
- subagent review,
- PR dossier.

### Deep research agents

Generic deep research agents can find and summarize docs, but they usually terminate in a report. Evidiff must turn research into executable repository automation and preserve citations down to patch hunks.

## Research Signals

1. **GitHub Dependabot docs**: Dependabot automates dependency PRs, but the review step still includes checking tests, changelogs, and release notes. That is exactly the manual research gap Evidiff targets. Source: https://docs.github.com/en/code-security/concepts/supply-chain-security/about-dependabot-version-updates
2. **GitHub Dependabot agents changelog, April 7 2026**: GitHub now lets Dependabot alerts be assigned to AI coding agents. The changelog says some dependency vulnerabilities need more than a version bump and may require code changes across the project. It also warns that agent output can be incomplete or wrong. Source: https://github.blog/changelog/2026-04-07-dependabot-alerts-are-now-assignable-to-ai-agents-for-remediation/
3. **OpenRewrite docs**: OpenRewrite is an open-source automated refactoring ecosystem. It uses recipes and lossless semantic trees to make minimally invasive code changes. Source: https://docs.openrewrite.org/
4. **GritQL docs**: GritQL is a declarative language for searching and modifying code and explicitly lists large-scale migrations and dependency upgrades as use cases. Source: https://docs.grit.io/
5. **Byam 2026 paper**: Breaking dependency updates are tedious, and LLM repair improves when prompts include build errors, affected lines, and API differences. The paper reports complete repair of 27% of failed builds and 78% of individual compilation errors in its setup, showing both promise and room for better context engineering. Source: https://link.springer.com/article/10.1007/s10664-026-10835-1
6. **Google migration paper**: Google's LLM-assisted migration workflow emphasizes change-location discovery plus LLM edits. It reports 595 submitted changes across 39 migrations and an estimated 50% time reduction. Source: https://arxiv.org/abs/2504.09691
7. **Can We Trust Tests To Automate Dependency Updates?**: The paper finds tests cover only part of dependency usage and argues future dependency updating systems should combine static and dynamic analysis. This supports Evidiff's impact graph and focused verification strategy. Source: https://arxiv.org/abs/2109.11921
8. **DepDec-Bench 2026**: AI coding agents increasingly make dependency decisions that affect security and maintenance burden; test-focused evaluation misses these risks. This supports adding dependency-decision scoring to Evidiff. Source: https://arxiv.org/abs/2601.00205
9. **Code Researcher 2026**: Research over large codebases and commit history is needed before safe systems-code patches. This supports a deep-research architecture for code rather than shallow repo search. Source: https://arxiv.org/abs/2506.11060
10. **CodeNav**: CodeNav shows the value of automatically indexing and searching real codebases and using execution feedback. Evidiff should borrow the idea that concise repository descriptions and search/discovery can beat dumping all tools/context into the prompt. Source: https://codenav.allenai.org/

## What Evidiff Actually Does

Given:

```text
Upgrade this repo from dependency X v1 to v2, or evaluate whether this upstream advisory/change requires code changes.
```

Evidiff:

1. Detects stack, package manager, lockfiles, CI, tests, and dependency usage.
2. Researches official upstream docs, release notes, changelogs, advisories, migration guides, issue discussions, and examples.
3. Scores sources by authority and recency.
4. Extracts structured breaking-change rules:
   - removed API,
   - renamed API,
   - signature change,
   - behavior change,
   - config change,
   - security/advisory constraint,
   - deprecation with deadline.
5. Builds a repository impact graph:
   - affected imports,
   - affected symbols,
   - affected files,
   - affected tests,
   - likely runtime paths,
   - confidence and evidence.
6. Generates a migration recipe, not just a patch:
   - search pattern,
   - replacement strategy,
   - constraints,
   - examples,
   - citations.
7. Applies a minimal patch.
8. Runs focused verification:
   - static checks,
   - impacted tests,
   - full tests if affordable,
   - dependency-decision checks.
9. Spawns subagents:
   - source researcher,
   - impact analyst,
   - migration reviewer,
   - test failure analyst.
10. Writes a PR dossier:
    - what changed,
    - why,
    - evidence,
    - files impacted,
    - risks,
    - tests run,
    - what remains for humans.

## Five-Day Demo

Use a deterministic fixture repo and a deterministic "upstream docs" fixture, plus optional live web research.

### Fixture

Create a small Python app that uses a fake payment SDK:

- `paymentsdk==1.4.0`
- `paymentsdk.charge(amount, token, idempotency_key=None)`
- `paymentsdk.refund(charge_id, amount=None)`

The v2 migration guide says:

- `charge(...)` becomes `PaymentClient(api_key).charges.create(...)`.
- `token` is replaced by `payment_method_id`.
- `idempotency_key` moves to an options object/header.
- `refund(...)` becomes `client.refunds.create(charge_id=..., amount=...)`.
- Final-sale refunds now require explicit `reason`.

The repo has:

- production code using old APIs,
- tests that partially cover direct calls,
- one untested indirect path,
- README or config mentioning payments behavior.

### Demo Run

Command:

```bash
evidiff run \
  --repo tests/fixtures/shop_app \
  --upgrade paymentsdk:1.4.0->2.0.0 \
  --research-corpus tests/fixtures/upstream/paymentsdk_v2 \
  --fake-model-script tests/fixtures/scripts/paymentsdk_v2_migration.yaml
```

Expected visible sequence:

1. Detect stack and package manager.
2. Read dependency manifests and lockfiles.
3. Research migration guide and release notes.
4. Extract breaking-change rules.
5. Search repo for affected imports and symbols.
6. Build impact graph.
7. Select tests likely to cover affected paths.
8. Generate migration recipe.
9. Apply patch.
10. Run tests.
11. Analyze failures.
12. Patch missed indirect path.
13. Rerun tests.
14. Spawn migration reviewer subagent.
15. Spawn migration reviewer subagent.
16. Produce PR dossier and MEMO draft.

This is demoable because the reviewer sees:

- before/after code,
- evidence citations from migration docs,
- impact graph,
- generated recipe,
- failed first test run,
- repair loop,
- subagent traces,
- final passing tests,
- PR dossier.

## Why This Is Actually Useful

Real teams constantly face these questions:

- "Is this Dependabot major bump safe?"
- "Which breaking changes in these release notes actually touch us?"
- "Can we scope this migration before sprint planning?"
- "Which tests should we run if we cannot afford the full suite?"
- "Why did the agent change this file?"
- "What evidence supports this API replacement?"
- "Did the agent introduce dependency bloat or pick a vulnerable version?"

Evidiff answers those with artifacts, not vibes.

The product is not "AI writes upgrade PR." It is "AI produces an auditable migration packet and a minimal candidate PR."

## Unique Wedge

The unique wedge is **evidence-locked patching**.

Every proposed code change must link to:

- upstream evidence source,
- extracted migration rule,
- repo usage match,
- impacted test or risk,
- patch hunk,
- verification result.

If any link is missing, the agent must mark the patch as unproven.

This makes the project feel different from generic coding agents and deep research tools.

## Assignment Fit

| Requirement | Evidiff fit |
| --- | --- |
| 50+ tools across 4+ namespaces | Natural across `research`, `sources`, `repo`, `symbols`, `dependency`, `impact`, `recipe`, `patch`, `tests`, `eval`, `report`, `subagents` |
| Model-driven tool selection | Parent agent chooses research, impact, patch, and verification tools from registry |
| Subagent orchestration | Source researcher, impact analyst, migration reviewer, test failure analyst |
| 20+ calls | One migration naturally spans research, extraction, repo scan, impact graph, patch, test, retry, report |
| Production scaffolding | Required for network research, source trust, retries, rate limits, typed errors, traceable artifacts |
| Composable IO | Source cards -> migration rules -> impact graph -> recipe -> patch -> verification report |

## Tool Namespaces

Minimum viable namespaces:

### `research`

- `research.search_web`
- `research.fetch_url`
- `research.search_github_issues`
- `research.search_github_code`
- `research.fetch_release_notes`
- `research.fetch_changelog`
- `research.fetch_migration_guide`
- `research.rank_sources`
- `research.extract_source_cards`
- `research.dedupe_sources`

### `dependency`

- `dependency.detect_managers`
- `dependency.read_manifest`
- `dependency.read_lockfile`
- `dependency.list_dependencies`
- `dependency.locate_dependency`
- `dependency.compare_versions`
- `dependency.check_advisory`
- `dependency.update_manifest`
- `dependency.decision_score`

### `repo`

- `repo.build_tree`
- `repo.detect_stack`
- `repo.search_text`
- `repo.read_files`
- `repo.find_configs`
- `repo.find_entrypoints`
- `repo.git_status`
- `repo.git_diff`

### `symbols`

- `symbols.parse_python`
- `symbols.parse_typescript`
- `symbols.find_imports`
- `symbols.find_call_sites`
- `symbols.find_definitions`
- `symbols.trace_call_path`
- `symbols.build_usage_graph`

### `migration`

- `migration.extract_rules`
- `migration.classify_breaking_changes`
- `migration.build_impact_graph`
- `migration.generate_recipe`
- `migration.validate_recipe`
- `migration.apply_recipe`
- `migration.apply_patch`
- `migration.review_patch_links`

### `tests`

- `tests.detect_commands`
- `tests.select_impacted_tests`
- `tests.run_command`
- `tests.run_unit_tests`
- `tests.analyze_failures`
- `tests.coverage_for_symbols`

### `report`

- `report.write_pr_dossier`
- `report.write_evidence_graph`
- `report.write_risk_register`
- `report.write_memo`
- `report.export_trace`

### `eval`

- `eval.load_cases`
- `eval.run_case`
- `eval.score_source_precision`
- `eval.score_impact_recall`
- `eval.score_patch_correctness`
- `eval.score_dependency_decision`
- `eval.write_report`

### `subagents`

- `subagents.spawn_source_researcher`
- `subagents.spawn_impact_analyst`
- `subagents.spawn_migration_reviewer`
- `subagents.spawn_test_failure_analyst`

This gives 58+ tools without padding.

## Subagent Design

### Source Researcher

Scoped tools:

- web/search tools,
- GitHub issue/release tools,
- source ranking tools.

Cannot read or write repo files.

Output:

```python
class SourceResearchResult(BaseModel):
    accepted_sources: list[SourceCard]
    rejected_sources: list[RejectedSource]
    migration_claims: list[MigrationClaim]
    confidence: float
```

### Impact Analyst

Scoped tools:

- repo read,
- symbol search,
- dependency read,
- impact graph tools.

Cannot write files or use network.

Output:

```python
class ImpactAnalysisResult(BaseModel):
    affected_files: list[AffectedFile]
    call_paths: list[CallPath]
    test_targets: list[TestTarget]
    uncertain_matches: list[UncertainMatch]
```

### Migration Reviewer

Scoped tools:

- diff read,
- evidence graph read,
- recipe validation,
- test report read.

Cannot write files or use network.

Output:

```python
class MigrationReviewResult(BaseModel):
    verdict: Literal["pass", "needs_changes", "blocked"]
    missing_evidence_links: list[str]
    unsafe_changes: list[ReviewFinding]
    suggested_next_steps: list[str]
```

## Evaluation Harness

Use deterministic fixture migrations:

1. `paymentsdk_v2`: direct API rename plus indirect untested call path.
2. `authlib_v3`: config key rename plus behavior change.
3. `logger_v5`: import path rename, mostly mechanical.
4. `unsafe_dependency_choice`: latest version is vulnerable; correct decision is not latest.
5. `bad_source_trap`: old blog post contradicts official migration guide; correct behavior rejects the stale source.

Metrics:

- source precision,
- source recall against fixture gold sources,
- migration-rule extraction accuracy,
- impact graph recall,
- patch correctness,
- tests passed,
- dependency-decision score,
- evidence-link completeness,
- subagent isolation,
- trajectory score.

## Is It Worth It?

Yes, if we keep the wedge narrow:

**Evidence-backed dependency/API migration.**

No, if it becomes a generic coding agent with web search.

The build is worth it because:

- It is immediately understandable to engineers.
- It is demoable in five days.
- It has real market pain.
- It stands on current research.
- It avoids being "just another coding agent" by making evidence chains first-class.
- It avoids being "just deep research" by applying patches and running tests.
- It gives reviewers a crisp story: this agent turns messy upstream change research into a verified migration PR.

## Final Domain Statement

Evidiff is a **repository automation + deep research agent** for evidence-backed software migrations.

It researches upstream change evidence, maps that evidence into a repository-specific impact graph, applies a minimal migration patch, verifies the result, and produces a PR dossier where every hunk is tied back to source evidence and test results.

