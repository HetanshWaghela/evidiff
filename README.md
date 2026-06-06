# Evidiff

Autonomous repository-automation and deep-research agent for evidence-backed
dependency/API migrations.

## Overview

Evidiff turns upstream change research into an auditable migration patch. It ranks
source evidence, extracts claims and rules, maps repository usages, applies exact
edits inside an isolated workspace, runs real tests, obtains an isolated reviewer
verdict, and writes a dossier where every applied hunk has a complete evidence
path. A migration is labeled **proven** only when every applied hunk links through
accepted source -> claim -> rule -> usage -> patch -> verification, and an
independent reviewer accepts. It does real work: a live model selects and
sequences the tools, the files are actually edited, and `pytest` actually runs.

A proven run can be published as a real pull request whose diff is the migration
and whose body is the evidence dossier — for example:
https://github.com/HetanshWaghela/evidiff-pydantic-demo/pull/1

## Quick Start

```bash
# Install
pip install -e ".[dev]"

# Run tests / linter
python -m pytest
python -m ruff check src tests

# Deterministic, network-free demo (paymentsdk replay)
python scripts/demo_paymentsdk_migration.py

# Inspect the model-driven tool registry
evidiff tools --json

# Live migration with a real model (opencode Zen / DeepSeek by default)
evidiff run --target pydantic --live-groq --provider opencode --allow-network \
  --artifact-root artifacts/runs/live_pydantic

# Open a real PR from a PROVEN run (fail-closed: refuses unproven runs)
evidiff publish artifacts/runs/live_pydantic --repo OWNER/REPO --base main

# Evaluation harness (derives proof from event streams + artifact hashes)
evidiff eval --cases evals/cases.yaml
```

## Viewers

Two read-only viewers render a run's event ledger and artifacts (they execute
nothing — they replay a finished run):

- **Web viewer** (`viewer/index.html`): a single-file, zero-backend viewer with
  phase-by-phase **playback**. The evidence chain assembles in sync with the run;
  clicking a patch hunk illuminates its full provenance.
  ```bash
  python -m http.server 8777
  # open http://127.0.0.1:8777/viewer/index.html?run=/artifacts/runs/<run>
  ```
- **TUI viewer** (`python -m evidiff.viewer.tui <run_dir>`): the same state rail,
  tool stream, and evidence expansion in the terminal.

## Architecture

Evidiff implements six typed planes:

1. **Evidence Plane** - source cards, migration claims
2. **Rule Plane** - migration rules from source evidence
3. **Repository Intelligence Plane** - usage matches, impact graphs
4. **Transformation Plane** - migration recipes, patch hunks
5. **Verification Plane** - test results, verification reports
6. **Dossier Plane** - PR-ready migration dossiers

Tool selection is model-driven and resolved through a registry; there is no
hand-routed dispatch. Phase advancement requires a semantic gate — the agent
cannot talk its way to "done." At evidence-critical points the runtime owns input
composition so the chain stays intact even when a weaker model threads
`$from_tool` references loosely.

## Assignment Proof

| Requirement | Executable proof |
|---|---|
| 50+ model-selected tools across 4+ namespaces | `evidiff tools --json` reports 76 tools across 10 namespaces; decisions resolve through the registry |
| Isolated subagents | Runs spawn `source_researcher` and `migration_reviewer` child runtimes with scoped registries, budgets, and event ledgers; the reviewer is denied `apply_patch` |
| 20+ call long-horizon run | The live pydantic migration and the deterministic demo each complete 20+ parent-visible calls with forced context compactions |
| Production scaffolding | Typed errors, retry/backoff, rate limiting, JSONL events, OpenTelemetry adapter, Docker, evals, and unit/integration tests |
| Composable tools | Integration tests validate source -> claim -> rule -> usage -> recipe -> patch -> verification -> dossier chains |

## Tool Registry

76 typed tools across 10 namespaces. `evidiff tools --json` reports the supported
count and tiers rather than hiding placeholders.

| Namespace | Tools |
|-----------|-------|
| dependency | 9 |
| research | 11 |
| repo | 10 |
| symbols | 7 |
| migration | 8 |
| tests | 8 |
| report | 7 |
| eval | 7 |
| subagents | 4 |
| github | 5 |

## Subagents

Subagent types with scoped tool registries, isolated contexts, budgets, and
structured immutable results:

- **source_researcher**: network/research tools only, cannot read the repo
- **migration_reviewer**: diff/evidence tools only, cannot patch
- **impact_analyst**: repo/symbol tools only, cannot patch
- **test_failure_analyst**: test tools only, cannot patch

## GitHub Publishing

`evidiff publish <run_dir> --repo OWNER/REPO` clones the target, applies the
proven migrated files on a fresh branch, pushes, and opens a pull request whose
body is the evidence dossier. It is **fail-closed**: it refuses to publish a run
that is not proven (override with `--allow-unproven`). Use `--dry-run` to print
every step without touching the network.

## Evaluation

```bash
evidiff eval --cases evals/cases.yaml
```

The evaluator derives proof objects from run events and artifact manifests — it
checks artifact hashes, child scope, applied-patch evidence, verification
results, expected outcomes, and forbidden behaviors rather than trusting a claimed
final status.

## Deployment Check

```bash
docker build -t evidiff .
docker run --rm evidiff
```

## Configuration

Copy `.env.example` to `.env`. The live path uses the opencode Zen gateway
(OpenAI-compatible) by default; a Groq adapter is also supported.

```
OPENCODE_API_KEY=your_key_here
OPENCODE_BASE_URL=https://opencode.ai/zen/go/v1
OPENCODE_MODEL=deepseek-v4-flash

# optional Groq adapter
GROQ_API_KEY=your_key_here
GROQ_BASE_URL=https://api.groq.com/openai/v1
GROQ_MODEL_TOOL=openai/gpt-oss-120b
```

`.env` is loaded only through the explicit CLI/configuration boundary; plain
library configuration and deterministic tests do not auto-load it. Never commit
`.env` (it is gitignored).

## Development

```bash
pip install -e ".[dev]"
python -m pytest                 # full suite
python -m pytest tests/unit      # unit
python -m pytest tests/integration
python -m ruff check src tests
```

## License

MIT
