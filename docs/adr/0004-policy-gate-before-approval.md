# ADR 0004: Policy gate before human approval

## Status

Accepted

## Context

Human approval is expensive attention. Asking an operator to review a plan that already violates SSH, encryption, or privilege rules wastes time and trains people to rubber-stamp. Policy checks belong in the machine path, before the interrupt.

Checkov and OPA are the usual tools in production pipelines. The demo still needs to run when those binaries are absent, and tests need deterministic fixtures.

## Decision

Insert a `policy_review` node after `plan` and before `human_approval`.

- Rules live in `policies/rules.yaml` with Checkov-style IDs, titles, and severities.
- The engine evaluates structured `stack.yaml` resources and scans Terraform files for high-risk literals.
- High and critical findings fail the gate and end the run as `policy_blocked`.
- Passing and failing fixtures under `fixtures/` prove both sides of the gate.
- A future Checkov/OPA adapter can feed the same `PolicyResult` shape without changing the graph.

## Consequences

- Humans only see plans that already cleared the encoded baseline.
- Policy failures are checkpointed and visible through `iac-deepagent status <run-id>`.
- The local engine is intentionally smaller than Checkov; it demonstrates the gate, the fixtures, and the graph transition rather than claiming full CIS coverage.
