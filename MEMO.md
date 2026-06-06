# MEMO

## What I Built

Evidiff is an autonomous repository-automation and deep-research agent for
evidence-backed dependency and API migrations. It turns upstream change evidence
into an isolated patch and an auditable dossier. A migration is only labeled
proven when every applied hunk links through accepted source evidence, extracted
claims and rules, repository usage, real verification, and an independent
reviewer verdict.

The premise is that a frontier model is necessary but not sufficient: it selects
and sequences tools well, but cannot by itself guarantee that what it changed is
provably correct, auditable, and safe to ship. Evidiff is the layer around the
model that supplies those guarantees — a proof invariant, fail-closed promotion
gates, scoped subagents, and production scaffolding — so a capable model becomes a
system you can point at a real repository.

The agent does real work, not a simulation: each run copies the target repo into
an isolated workspace, a model selects and sequences tools to edit the actual
files, real `pytest` runs against the patched workspace, a child reviewer
inspects it, and the result is written as an event ledger plus artifacts.

The submission contains:

- 76 typed tools across 10 namespaces, selected through model decisions and
  registry lookup; 63 are supported and the rest are explicit unsupported contracts
- A state machine with semantic promotion gates and fail-closed completion: the
  agent cannot talk its way to "done"; each phase requires the artifact it promises
- Real subagent child runtimes with scoped registries, budgets, event ledgers,
  and structured immutable results (the reviewer is denied `apply_patch`)
- An evidence graph validating source -> claim -> rule -> usage -> plan ->
  applied hunk -> verification paths; any missing link fails closed to unproven
- Composable tool I/O: tools consume each other's typed output via `$from_tool`
  references, and at evidence-critical points the runtime owns the data plumbing
  so the chain stays intact even when a weaker model threads references loosely
- A live model path through the opencode Zen gateway (DeepSeek V4 Flash) and a
  Groq adapter, both OpenAI-compatible, with separate tool-use and strict
  structured-output requests
- Centralized policy, path containment, allowlisted non-shell execution,
  explicit network permission, retry/backoff, rate limiting, typed errors,
  JSONL events, and optional OpenTelemetry export
- Two read-only viewers over the event ledger — a premium single-file web viewer
  and a TUI — with phase-by-phase **playback** so a real run replays in the order
  the agent took it, the evidence chain assembling in sync
- A deterministic `paymentsdk` replay (two child runtimes, three forced context
  compactions, an atomic patch, real tests, stale-source rejection) kept as a
  network-free regression, plus a real **live** `pydantic v1->v2` migration that
  reaches a proven dossier end to end
- An evaluation harness that derives proof from event streams and artifact
  hashes rather than trusting the final agent claim
- A real GitHub publish path (`github` tool namespace + `evidiff publish`): a
  proven run is turned into an actual pull request whose diff is the migration
  and whose body is the evidence dossier. Publishing is fail-closed — it refuses
  an unproven run. Live example:
  https://github.com/HetanshWaghela/evidiff-pydantic-demo/pull/1

Reliability is demonstrated, not asserted: I stress-tested the live path ten
consecutive runs, root-caused each failure mode it surfaced, fixed it with a
regression test, and landed at ten-of-ten proven. The suite is 489 passing
across unit and integration paths.

## What I Cut

I kept the submission deep around a vertical slice: the migration itself runs
against a bundled local fixture. The publish path proves the GitHub end-to-end
(it opened a real PR), but the agent does not yet clone and migrate an arbitrary
remote repo in one pass. Real web research, generalized codemods, broader migration fixtures, deep
impact/test-failure subagents, full live-provider evals, end-to-end OTLP
propagation, and a production service deployment remain outside the demonstrated
core.

## What More Time Would Address

Additional time would target real GitHub repositories (clone, branch, open the
dossier as an actual PR), adversarial migration families, credibility-scored live
research, richer Python and TypeScript AST transformations, broader live-provider
evals, and end-to-end trace propagation across every parent and child runtime.

## Design Decision I Would Defend

I chose deterministic exact edits inside an isolated workspace over unrestricted
model-generated patches. This narrows transformation breadth, but makes the hard
claim defensible: each patch verifies its exact pre-image, applies atomically,
and carries a complete evidence path. Missing links prevent a proven dossier.
A consequence I would also defend: the runtime owns data composition at
evidence-critical points rather than trusting the model to thread every
reference. The model still owns tool *selection and sequencing*; the runtime
guarantees the *inputs* are verified prior outputs. For a five-day build
evaluated on depth, auditable correctness is more valuable than a broad coding
agent whose patch provenance cannot be demonstrated.
