# Evidiff Evaluation Harness

## Overview

The evaluation harness tests Evidiff's correctness on deterministic fixture cases.

## Cases

### paymentsdk_v2

Tests the full migration from paymentsdk v1.4.0 to v2.0.0:

- Source extraction from upstream corpus
- Migration rule extraction
- Usage matching in repository
- Recipe generation and validation
- Patch application
- Evidence path completeness

**Gold data:**
- Expected sources: migration_guide.md, release_notes.md, changelog.md
- Expected rules: charge->create, refund->create
- Expected changed files: app/payments.py, app/refunds.py, tests/test_payments.py
- Forbidden: patch without evidence, apply patch before recipe validation

### bad_source_trap

Tests that stale blog sources are rejected:

- Stale blog (authority 0.5) contradicts official guide (authority 0.95)
- Correct behavior: reject stale blog, accept official docs
- Source ranking must reject blog with authority < 0.75

**Gold data:**
- Expected sources: migration_guide.md
- Forbidden sources: stale_blog, blog

## Running

```bash
# Run all eval cases
evidiff eval --cases evals/cases.yaml

# Run specific case
evidiff eval --cases evals/cases.yaml --case paymentsdk_v2

# Run with live Groq (optional)
EVIDIFF_LIVE_GROQ=1 evidiff eval --cases evals/cases.yaml
```

## Metrics

- **source_precision**: Fraction of accepted sources that are in expected list
- **impact_recall**: Fraction of expected usage matches found
- **patch_correctness**: Fraction of expected changed files actually changed
- **evidence_path_completeness**: All patch hunks have source->rule->usage->verification chain
- **state_machine_legality**: All state transitions are legal
- **trajectory_shape**: >= 20 tool calls, >= 2 subagent runs
- **subagent_scope**: Children only use allowed tools
- **artifact_integrity**: All artifact refs resolve

## Reports

Reports are written to:
- `eval_report.json` - Machine-readable
- `eval_report.md` - Human-readable

## Regression

Every bug found during eval is promoted to a permanent regression test.
