# ADR 0001: LangGraph checkpoints for long IaC runs

## Status

Accepted

## Context

Multi-stack Infrastructure-as-Code deployments are long-running, stateful, and failure-prone. A network stack can succeed, a cluster stack can hang, and the operator process can die before the application stack is applied. Re-running the whole pipeline from scratch is expensive and unsafe: already-created resources may be mutated twice, and operators lose the plan and policy evidence that justified the change.

The agent therefore needs durable execution: a run must be addressable by ID, inspectable after a crash, and resumable from the last completed step.

## Decision

Use LangGraph as the workflow runtime and persist every super-step with a checkpointer.

- SQLite (`langgraph-checkpoint-sqlite`) is the default backend so the demo runs locally with zero extra services.
- The checkpointer interface is backend-agnostic. Postgres is supported through `langgraph-checkpoint-postgres` when `IAC_DEEPAGENT_CHECKPOINT_BACKEND=postgres` and a database URI are provided.
- The LangGraph `thread_id` is the public run ID. Operators resume with `iac-deepagent resume <run-id>`.
- An additional SQLite apply ledger records per-stack completion. LangGraph re-executes a node that crashed mid-flight; the ledger makes `staged_apply` idempotent so a finished stack is not applied twice.

## Consequences

- A process crash, laptop sleep, or CI timeout does not erase plan, policy, or apply progress.
- Resume semantics stay explicit: `invoke(None)` continues unfinished work, and `Command(resume=...)` answers an interrupt.
- SQLite is sufficient for a single-operator demo. Concurrent multi-worker deployments should switch to Postgres.
- Graph state alone is not enough for mid-node crashes, so the apply ledger is part of the durability design rather than an optional cache.
