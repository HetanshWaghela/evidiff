# MEMO

## What Was Built

Evidiff: an autonomous repository automation and deep research agent for evidence-backed dependency/API migrations.

Core capability: researches upstream dependency changes, maps them to repository-specific impact, generates a migration recipe, applies a minimal patch, verifies the result, and writes a PR-ready migration dossier where every patch hunk links back to source evidence.

### Key Components

- **67 tools** across 9 namespaces with Tier A/B/C classification
- **State machine** with promotion gates and legal transitions
- **Subagent orchestration** with scoped registries and child runtimes
- **Evidence graph** with path validation for source -> rule -> usage -> patch -> verification
- **Groq model client** with separate tool-use and structured-output paths
- **Executor integration** on the runtime path for policy, rate-limit, retry, and tracing hooks
- **Policy layer** with path, shell, network, and write checks
- **Rate limiting** with token bucket and retry-after support
- **Context compaction** with artifact ref preservation
- **Evaluation harness** with paymentsdk_v2 and bad_source_trap cases
- **Deterministic demo** with 22+ tool calls and 2 subagent runs

## What Was Cut

- Live Groq demo path (Groq client exists but demo uses FakeModelClient for determinism)
- Real web research beyond fixture corpus
- Impact analyst and test failure analyst subagents (stubs only)
- Additional eval cases beyond paymentsdk_v2 and bad_source_trap
- Rich TypeScript parsing
- Full OTLP exporter wiring
- Production deployment with Docker Compose

## What Additional Time Would Address

- Real web research integration with source credibility scoring
- More fixture migration cases (authlib, logger, unsafe dependency)
- Richer AST parsing for Python and TypeScript
- Full OpenTelemetry collector integration
- Production deployment with Docker Compose
- More comprehensive eval metrics
- Stronger live-provider evals that exercise Groq instead of the deterministic fake model

## One Defensible Design Decision

**Evidence-locked patching as a first-class invariant.** Every automatic patch must trace back through the evidence graph: source card -> migration claim -> migration rule -> usage match -> patch plan -> patch hunk -> verification result. If any link is missing, the patch is marked "unproven" rather than silently applied. This is the core differentiator from generic coding agents and makes Evidiff's output auditable by construction, not by review after the fact.
