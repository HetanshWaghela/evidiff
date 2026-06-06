# Evidiff

**Evidence-locked autonomous code migration.** Evidiff is an agent that performs
dependency and API migrations and then *proves* them: every line it changes traces
back through an unbroken chain of evidence — source document → claim → rule →
repository usage → applied patch → passing test → independent reviewer — or the
migration is not allowed to call itself done.

It does real work, not a simulation. A live model selects and sequences the tools,
the target repository is copied into an isolated workspace, the files are actually
edited, `pytest` actually runs against the patched code, and a separate reviewer
subagent inspects the result before anything is labeled **proven**.

## Why

Automated migrations are easy to *attempt* and hard to *trust*. A patch that makes
the tests green still leaves you asking: did it change the right things, for the
right reasons, and can I see why? Evidiff treats that question as a first-class
invariant. A migration is **proven** only when every applied hunk links through
accepted `source → claim → rule → usage → patch → verification`, and an independent
reviewer accepts. Any broken link fails closed to **unproven** — the agent cannot
talk its way to done.

A frontier model is *necessary but not sufficient* for this. The model is good at
selecting and sequencing tools; it cannot, on its own, guarantee that what it
changed is provably correct, auditable, and safe to ship. Evidiff is the layer
that supplies those guarantees around the model — the proof invariant, the
fail-closed state machine, the scoped subagents, and the production scaffolding —
turning a capable model into a system you can put in front of a real repository.

A proven run can be turned into a real pull request whose diff *is* the migration
and whose body *is* the evidence dossier — for example:
https://github.com/HetanshWaghela/evidiff-pydantic-demo/pull/1

## Quick Start

```bash
# Install
pip install -e ".[dev]"

# Run tests / linter
python -m pytest
python -m ruff check src tests

# Deterministic, network-free demo (replays a full proven migration)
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

Two read-only viewers render a run's event ledger and artifacts. They execute
nothing — they replay a finished run from its `events.jsonl` and artifact files.

### Web viewer

`viewer/index.html` — a single-file, zero-backend viewer with phase-by-phase
**playback**. The evidence chain assembles in sync with the run, and clicking any
patch hunk illuminates its full provenance.

```bash
python -m http.server 8777
# then open:
# http://127.0.0.1:8777/viewer/index.html?run=/artifacts/runs/<run>
```

Controls: **Space** play/pause · **← / →** step event · **[ / ]** step phase ·
click a hunk to highlight its lineage.

### Terminal viewer (TUI)

`python -m evidiff.viewer.tui <run_dir>` — the same state rail, parent/child tool
stream, source accept/reject moment, and hunk → evidence-chain expansion, in the
terminal. The header truthfully shows **LIVE** (gold) vs **DETERMINISTIC REPLAY**.

```bash
# Interactive — press 1-9 to select a hunk and expand its evidence chain, q to quit
python -m evidiff.viewer.tui artifacts/runs/live_badge_check

# Non-interactive — render one hunk's full chain + diff (good for piping / screenshots)
python -m evidiff.viewer.tui artifacts/runs/live_badge_check --hunk applied_272ba133f754
```

## Architecture

Evidiff implements six typed planes:

1. **Evidence Plane** — source cards, migration claims
2. **Rule Plane** — migration rules derived from source evidence
3. **Repository Intelligence Plane** — usage matches, impact graphs
4. **Transformation Plane** — migration recipes, patch hunks
5. **Verification Plane** — test results, verification reports
6. **Dossier Plane** — PR-ready migration dossiers

Tool selection is model-driven and resolved through a registry; there is no
hand-routed dispatch. The agent moves through a state machine
(`init → discover_repo → research_upstream → extract_rules → map_impact →
plan_recipe → apply_patch → verify → review → dossier → done`), and each
transition requires a **semantic gate**: the tool output must actually contain the
artifact the phase promises, or the state machine refuses to advance.

At evidence-critical points the runtime owns input composition, so the chain stays
intact even when a weaker model threads `$from_tool` references loosely. The model
still chooses *which* tool and *when*; the runtime guarantees the *inputs* are the
verified prior outputs.

## Tool Registry

76 typed tools across 10 namespaces. `evidiff tools --json` reports the supported
count and support tiers rather than hiding placeholders.

| Namespace | Tools | Purpose |
|-----------|-------|---------|
| research | 11 | source extraction, ranking, claims |
| repo | 10 | repository discovery and diffing |
| dependency | 9 | manifest parsing, dependency location |
| migration | 8 | rules, impact graph, recipe, patching |
| tests | 8 | command detection, running, verification |
| symbols | 7 | Python/TypeScript symbol analysis |
| report | 7 | dossier and evidence-graph assembly |
| eval | 7 | proof reconstruction from run artifacts |
| github | 5 | clone, branch, commit/push, open PR |
| subagents | 4 | spawn isolated child runtimes |

## Subagents

Subagent types run as real child runtimes with scoped tool registries, isolated
contexts, budgets, event ledgers, and structured immutable results:

- **source_researcher** — network/research tools only; cannot read the repo
- **migration_reviewer** — diff/evidence tools only; **denied `apply_patch`**
- **impact_analyst** — repo/symbol tools only; cannot patch
- **test_failure_analyst** — test tools only; cannot patch

## GitHub Publishing

`evidiff publish <run_dir> --repo OWNER/REPO` clones the target, applies the proven
migrated files on a fresh branch, pushes, and opens a pull request whose body is
the evidence dossier. It is **fail-closed**: it refuses to publish a run that is
not proven (override with `--allow-unproven`). Use `--dry-run` to print every step
without touching the network.

## Evaluation

```bash
evidiff eval --cases evals/cases.yaml
```

The evaluator derives proof objects from run events and artifact manifests — it
checks artifact hashes, child scope, applied-patch evidence, verification results,
expected outcomes, and forbidden behaviors rather than trusting a claimed final
status.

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
