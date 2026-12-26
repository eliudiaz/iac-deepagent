# iac-deepagent

Long-running multi-stack Infrastructure-as-Code deployments fail in the gaps between plan, approval, apply, and rollback, so this project runs that lifecycle as a resumable LangGraph deep agent with policy gates, human interrupts, and durable checkpoints.

## Architecture

```mermaid
flowchart TD
    CLI[CLI / library] --> Runtime[DeepAgentRuntime]
    Runtime --> Graph[LangGraph workflow]
    Graph --> Plan[plan]
    Plan --> Policy[policy_review]
    Policy -->|fail| Blocked[policy_blocked]
    Policy -->|pass| Approve[human_approval interrupt]
    Approve -->|reject| Rejected[rejected]
    Approve -->|approve| Apply[staged_apply]
    Apply --> Verify[verify]
    Verify -->|pass| Success[succeeded]
    Verify -->|fail| Rollback[rollback]
    Plan --> Subagents[stack subagents]
    Subagents --> Network[network]
    Subagents --> Cluster[cluster]
    Subagents --> App[app]
    Graph --> Checkpoints[(SQLite checkpoints)]
    Apply --> Ledger[(apply ledger)]
    Graph --> OTel[OpenTelemetry spans]
```

The parent agent plans the deployment, then hands each stack to a subagent. Stacks apply in dependency order: `network` → `cluster` → `app`. The default runner simulates Terraform/OpenTofu locally. Optional `--runner terraform` uses `tofu` or `terraform` with the sample local-provider configurations.

## Quick Start

```bash
python -m pip install -e .
iac-deepagent run --dry-run
iac-deepagent resume <run-id> --approve
```

The second command prints a `run_id` and pauses for approval. Pass that ID to the third command. For an unattended demo:

```bash
iac-deepagent run --dry-run --auto-approve
```

No cloud credentials, cluster, or model API key are required.

## What the agent does

1. **Plan.** Discovers stacks, builds the dependency DAG, and asks a subagent per stack for actions, risks, and rollback notes.
2. **Policy review.** Evaluates Checkov/OPA-style rules before anyone is asked to approve.
3. **Human approval.** Interrupts the graph and persists state until `resume --approve` or `--reject`.
4. **Staged apply.** Applies stacks in order and records each success in an idempotent ledger.
5. **Verify.** Checks outputs and upstream dependencies.
6. **Rollback.** On verify failure, destroys applied stacks in reverse order.

A run can be interrupted at the approval gate or crash mid-apply. Resume by run ID continues from the last durable checkpoint.

## CLI

| Command | Purpose |
| --- | --- |
| `iac-deepagent run --dry-run` | Start a run and pause for approval |
| `iac-deepagent run --dry-run --auto-approve` | Full dry-run without an interrupt |
| `iac-deepagent resume <run-id> --approve` | Continue after approval or a crash |
| `iac-deepagent status <run-id>` | Show checkpointed state |
| `iac-deepagent list` | List known runs |
| `iac-deepagent demo` | Dry-run with auto-approval |

Useful flags:

- `--policy-fixture failing` loads the non-compliant fixture stacks
- `--fail-verify app` injects a verify failure and triggers rollback
- `--crash-after network` simulates a process crash after the first stack
- `--runner terraform` uses OpenTofu/Terraform when installed
- `--checkpoint-backend postgres` uses Postgres when the extra and URI are configured

## Sample stacks

| Stack | Depends on | Role |
| --- | --- | --- |
| `network` | — | Private VPC, subnets, security group |
| `cluster` | `network` | Local kind-style Kubernetes cluster |
| `app` | `cluster` | Demo web workload and artifact bucket |

Each stack includes `stack.yaml` for the simulator and policy engine, plus Terraform that writes local files only.

## Policy

`policies/rules.yaml` defines the gate:

- SSH and the Kubernetes API must not be open to the world
- Required tags: `owner`, `environment`, `project`
- Encryption at rest for volumes and buckets
- No privileged or host-network workloads
- VPC/subnet CIDRs must be RFC1918
- Object storage must stay private

`fixtures/passing` is compliant. `fixtures/failing` is intentionally broken and is blocked before approval.

## Checkpointing and resume

SQLite is the default checkpointer (`.iac-deepagent/checkpoints.sqlite`). The run ID is the LangGraph thread ID.

```bash
iac-deepagent run --crash-after network --auto-approve
iac-deepagent resume <run-id>
```

Postgres is available as an optional backend:

```bash
pip install 'iac-deepagent[postgres]'
export IAC_DEEPAGENT_CHECKPOINT_BACKEND=postgres
export IAC_DEEPAGENT_POSTGRES_URI=postgresql://user:pass@localhost:5432/iac
```

See [ADR 0001](docs/adr/0001-langgraph-checkpoints-for-long-iac-runs.md) and [ADR 0002](docs/adr/0002-human-in-the-loop-interrupts.md).

## Telemetry

Each graph node and stack step emits OpenTelemetry spans (`iac.graph.*`, `iac.stack.*`, `iac.subagent.*`). The CLI prints traces to the console by default. Set `OTEL_EXPORTER_OTLP_ENDPOINT` to export over OTLP/HTTP. Use `--no-trace` to silence the console exporter.

## Development

```bash
python -m pip install -e ".[dev]"
pytest
```

CI runs the test suite, an auto-approved dry-run, and an interrupt/resume flow on Python 3.11 and 3.12.

## Architecture decisions

- [ADR 0001: LangGraph checkpoints for long IaC runs](docs/adr/0001-langgraph-checkpoints-for-long-iac-runs.md)
- [ADR 0002: Human-in-the-loop interrupts](docs/adr/0002-human-in-the-loop-interrupts.md)
- [ADR 0003: Simulation-first local runner](docs/adr/0003-simulation-first-local-runner.md)
- [ADR 0004: Policy gate before approval](docs/adr/0004-policy-gate-before-approval.md)

## License

MIT. See [LICENSE](LICENSE).

## Author & Maintainer

**Eliú Díaz** ([@eliudiaz](https://github.com/eliudiaz))  
Founder & CTO at [D&DD Tech](https://www.dyddtech.com)

This repository is a public portfolio project. It uses only sample infrastructure and synthetic demo data.
