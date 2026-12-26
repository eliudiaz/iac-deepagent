# ADR 0002: Human-in-the-loop interrupts before apply

## Status

Accepted

## Context

IaC applies change shared infrastructure. Even with a clean plan and a passing policy review, a human still needs to accept blast radius, maintenance windows, and residual risk. Static "pause before apply" flags are not enough: the approval request must include the plan summary, policy findings, and run ID, and the process must be allowed to exit while waiting.

Polling a database from a custom state machine can work, but it duplicates persistence, resume, and timeout logic that the workflow runtime already needs for crash recovery.

## Decision

Pause the graph with LangGraph `interrupt()` inside the `human_approval` node.

- The interrupt payload is JSON-serializable and includes the run ID, plan summary, stack order, and policy result.
- The CLI prints resume instructions and exits. The checkpoint remains durable.
- Resume uses `Command(resume={"approved": true|false, ...})` with the same run ID.
- `--auto-approve` is available for CI and unattended dry-runs. It bypasses the interrupt but still records an approval object in state.
- Policy failure never reaches the interrupt. Humans are asked to approve only plans that already passed the gate.

## Consequences

- Approval can happen minutes or days later, from a different process, without keeping the original Python interpreter alive.
- The same checkpoint machinery used for crash recovery also powers human-in-the-loop, which keeps the operational model small.
- Node code before `interrupt()` re-runs on resume, so the approval node keeps side effects idempotent and writes the awaiting-approval catalog record before pausing.
- Auto-approval is an explicit operator choice, not a silent default.
