---
review_agents:
  - ce-correctness-reviewer
  - ce-reliability-reviewer
  - ce-security-reviewer
  - ce-testing-reviewer
  - ce-maintainability-reviewer
  - ce-agent-native-reviewer

document_review_agents:
  - ce-coherence-reviewer
  - ce-feasibility-reviewer
  - ce-scope-guardian-reviewer
  - ce-security-lens-reviewer
  - ce-product-lens-reviewer

phase_gates:
  runtime:
    - registry_contract
    - model_driven_tool_selection
    - typed_errors
    - fake_model_determinism
  tools:
    - fifty_plus_tools
    - four_plus_namespaces
    - generated_registry_manifest
    - composition_chain_tests
  subagents:
    - isolated_child_runtime
    - scoped_child_registry
    - independent_child_context
    - child_trace_id
    - structured_child_result
  context:
    - working_memory_model
    - forced_compaction_test
    - artifact_reference_integrity
    - plan_coherence_check
  production:
    - retry_backoff_with_jitter
    - rate_limit_isolation
    - policy_denial_paths
    - otel_traces
    - jsonl_event_logs
  evals:
    - deterministic_fixture_cases
    - trajectory_scoring
    - policy_denial_success_case
    - long_horizon_demo_assertions
---

# Compound Engineering Settings

Use this file as the local review and phase-gate contract for Evidiff.

When the Compound Engineering plugin is available, run the normal workflow:

```text
/ce:plan
/deepen-plan
/ce:work
/ce:review
/ce:compound
```

When the plugin is unavailable, manually simulate the same workflow and keep the artifacts in:

- `docs/plans/`
- `docs/reviews/`
- `docs/solutions/`

The highest-risk review targets are the Groq model client, runtime loop, registry, evidence-locked patching invariants, subagent orchestration, context compaction, policy/retry/rate-limit code, and eval harness.
