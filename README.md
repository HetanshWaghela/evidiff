# Evidiff

Autonomous repository automation and deep research agent for evidence-backed dependency/API migrations.

## Overview

Evidiff researches upstream dependency/API/spec changes, maps them to repository-specific impact, generates a migration recipe, applies a minimal patch, verifies the result, and writes a PR-ready migration dossier where every patch hunk links back to source evidence.

## Quick Start

```bash
# Install
pip install -e ".[dev]"

# Run tests
python -m pytest

# Run linter
python -m ruff check src tests

# Run demo
python scripts/demo_paymentsdk_migration.py

# Use CLI
python -m evidiff.cli tools --json
python -m evidiff.cli run
python -m evidiff.cli eval --cases evals/cases.yaml
```

## Architecture

Evidiff implements six typed planes:

1. **Evidence Plane** - Source cards, migration claims
2. **Rule Plane** - Migration rules from source evidence
3. **Repository Intelligence Plane** - Usage matches, impact graphs
4. **Transformation Plane** - Migration recipes, patch hunks
5. **Verification Plane** - Test results, verification reports
6. **Dossier Plane** - PR-ready migration dossiers

## Tool Registry

67 tools across 9 namespaces:

| Namespace | Tools | Status |
|-----------|-------|--------|
| dependency | 9 | 3 Tier A, 6 Tier C |
| research | 10 | 2 Tier A, 8 Tier C |
| repo | 9 | 3 Tier A, 6 Tier C |
| symbols | 7 | 3 Tier A, 4 Tier C |
| migration | 8 | 8 Tier A |
| tests | 7 | 4 Tier A, 3 Tier C |
| report | 6 | 2 Tier A, 4 Tier C |
| eval | 7 | 7 Tier A |
| subagents | 4 | 4 Tier A |

## Demo

The deterministic demo runs a paymentsdk v1.4.0 -> v2.0.0 migration:

```bash
python scripts/demo_paymentsdk_migration.py
```

Expected output:
- 22+ tool calls
- 2 subagent runs (source_researcher, migration_reviewer)
- Legal state progression through all states
- No tool errors
- Migration dossier written

## Subagents

Four subagent types with scoped tool registries:

- **source_researcher**: Network tools only, cannot read repo
- **migration_reviewer**: Diff/evidence tools only, cannot patch
- **impact_analyst**: Repo/symbol tools only, cannot patch
- **test_failure_analyst**: Test tools only, cannot patch

## Evaluation

Two submission-core eval cases:

```bash
python -m evidiff.cli eval --cases evals/cases.yaml
```

Cases:
- `paymentsdk_v2`: Full migration with evidence path validation
- `bad_source_trap`: Stale blog source rejection

## Configuration

Copy `.env.example` to `.env` and configure Groq API credentials:

```
GROQ_API_KEY=your_key_here
GROQ_BASE_URL=https://api.groq.com/openai/v1
GROQ_MODEL_TOOL=openai/gpt-oss-120b
GROQ_MODEL_STRUCTURED=openai/gpt-oss-120b
```

## Development

```bash
# Install with dev dependencies
pip install -e ".[dev]"

# Run tests
python -m pytest

# Run unit tests only
python -m pytest tests/unit

# Run integration tests
python -m pytest tests/integration

# Lint
python -m ruff check src tests

# Format
python -m ruff format src tests
```

## License

MIT
