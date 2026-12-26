# iac-deepagent

![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)
![License](https://img.shields.io/badge/license-MIT-037F0C)
![LangGraph](https://img.shields.io/badge/LangGraph-1.3-0972D3)
![Checkpoints](https://img.shields.io/badge/checkpoints-SQLite%20%7C%20Postgres-232F3E)
![Telemetry](https://img.shields.io/badge/telemetry-OpenTelemetry-B45309)

Long-running multi-stack Infrastructure-as-Code changes fail in the gaps between plan, policy, approval, apply, and rollback. `iac-deepagent` runs that lifecycle as a LangGraph control plane with durable checkpoints, a fail-closed policy gate, a human-in-the-loop interrupt, staged apply, verification, and reverse-order rollback. The default path is a local simulator: no cloud account, cluster, or model API key is required.

![iac-deepagent reference architecture](docs/diagrams/architecture.svg)

## Problem statement and architectural drivers

A three-stack deployment (`network` → `cluster` → `app`) is a single change window. If the operator process dies after `network` is applied, a naive re-run can mutate finished stacks, lose the plan that justified the change, and skip the approval record. The design is driven by five constraints:

1. **Durability.** A run must survive process exit and resume by a stable ID.
2. **Fail closed.** High or critical policy findings stop the run before a human is asked to approve.
3. **Human authority.** Apply does not start until approval, unless the operator passes `--auto-approve`.
4. **Idempotent mutation.** A crashed `staged_apply` node must not recreate stacks already recorded in the apply ledger.
5. **Bounded blast radius.** The default runner writes local JSON only. Verify failure destroys applied stacks in reverse dependency order.

The planner is deterministic. `DeepPlanner` discovers stacks, builds the dependency DAG, and assigns one `StackAgent` per stack. That keeps the demo reproducible without model credentials.

## Architecture walkthrough

The numbered flows below match `docs/diagrams/architecture.svg`.

| Flow | What happens | Implementation |
| --- | --- | --- |
| 1 | Operator invokes the CLI | `src/iac_deepagent/cli.py` — `run`, `resume`, `status`, `list`, `policy`, `demo` |
| 2 | CLI builds `DeepAgentRuntime` | `src/iac_deepagent/runtime.py`, `config.py`, `checkpoint.py` |
| 3 | `plan` builds the staged DAG | `nodes/plan.py`, `agents/planner.py`, `agents/stack_agent.py` |
| 4 | `policy_review` fails closed | `nodes/policy_review.py`, `policy/engine.py`, `policies/rules.yaml` |
| 5 | `human_approval` interrupts or auto-approves | `nodes/human_approval.py`, LangGraph `interrupt()` |
| 6 | `staged_apply` mutates stacks in order | `nodes/staged_apply.py`, `stacks/simulator.py` or `stacks/terraform.py` |
| 7 | `verify` failure routes to `rollback` | `nodes/verify.py`, `nodes/rollback.py`, `graph.py` |

`DeepAgentRuntime.start()` allocates a 12-character `run_id` unless `--run-id` is set. That value is the LangGraph `thread_id`. The runtime opens a checkpointer, compiles the graph in `graph.py`, and invokes it. `RunCatalog` in `store.py` records operator-facing status in `.iac-deepagent/runs.sqlite`. LangGraph writes graph channels to `.iac-deepagent/checkpoints.sqlite`.

Stack work for a run lives under `.iac-deepagent/runs/<run-id>/`:

- `plans/<stack>.json` — simulator plan output
- `state/<stack>.json` — applied state when `--dry-run` is not set

`Settings` resolves the project root from `IAC_DEEPAGENT_ROOT`, the current directory, or the installed package parents when both `stacks/` and `policies/` exist. The work directory defaults to `<root>/.iac-deepagent` unless `IAC_DEEPAGENT_HOME` is set.

### Control plane nodes

`graph.py` compiles this topology:

```text
START → plan → policy_review → human_approval → staged_apply → verify → END
                     │                │                         │
                     └─ policy_blocked└─ rejected               └─ rollback → END
```

- `plan` calls `DeepPlanner.plan()` and stores `order`, `stages`, `reasoning`, and `summary`.
- `policy_review` evaluates `stack.yaml` resources, `*.tf` files, and any `terraform show -json` / `tofu show -json` plan documents. High and critical findings set status `policy_blocked` and end the graph.
- `human_approval` writes `awaiting_approval`, then calls `interrupt()` with the run ID, plan summary, stack order, and policy result. `--auto-approve` records `actor=auto` and skips the interrupt.
- `staged_apply` applies `network`, then `cluster`, then `app`. Finished stacks are skipped via `apply_ledger`. `--crash-after <stack>` raises `SimulatedCrash` once, after that stack is ledgered.
- `verify` checks outputs and upstream dependencies. `--fail-verify <stack>` injects a failure. Success sets `succeeded`. Failure routes to `rollback`.
- `rollback` destroys applied stacks in reverse ledger order and clears ledger rows. Terminal status is `rolled_back`.

### Policy and approval gate

`policies/rules.yaml` defines fourteen Checkov/OPA-style rules. The local engine does not invoke the Checkov or OPA binaries. `iac-deepagent policy <target> --format text|json|sarif` evaluates a directory, `stack.yaml`, `.tf` file, or plan JSON and exits `2` when high or critical findings exist.

| Rule | Severity | Check |
| --- | --- | --- |
| `CKV_IAC_001` | high | SSH (`22`) must not be open to `0.0.0.0/0` or `::/0` |
| `CKV_IAC_002` | high | Taggable resources need `owner`, `environment`, `project` |
| `CKV_IAC_003` | high | Volumes, buckets, and disks must set `encrypted: true` |
| `CKV_IAC_004` | critical | Workloads cannot set `privileged` or `host_network` |
| `CKV_IAC_005` | high | VPC and subnet CIDRs must be RFC1918 |
| `CKV_IAC_006` | critical | Kubernetes API (`6443`) must not be public |
| `CKV_IAC_007` | high | Bucket ACL cannot be `public-read` or `public-read-write` |
| `CKV_IAC_008` | critical | IAM policies cannot grant `Action=*` or `Resource=*` |
| `CKV_IAC_009` | critical | Database ports `3306`/`5432`/`6379` cannot be public; databases cannot set `publicly_accessible` |
| `CKV_IAC_010` | high | Buckets must enable versioning, server-side encryption, and logging |
| `CKV_IAC_011` | critical | IaC variables cannot embed plaintext passwords, tokens, or secret keys |
| `CKV_IAC_012` | high | Production stateful resources must set `deletion_protection: true` |
| `CKV_IAC_013` | high | Wildcard ingress or egress on critical ports is forbidden |
| `CKV_IAC_014` | high | Plan JSON cannot contain unexpected delete/replace actions or resource drift |

`fixtures/passing` mirrors the default stacks and includes a create-only `plan.json`. `fixtures/failing` is intentionally non-compliant and includes a destructive plan document. `--policy-fixture failing` loads `fixtures/failing`.

### Execution plane

`--runner simulate` (default) uses `SimulationRunner`. It never calls a cloud API. `--dry-run` still plans and writes plan JSON, and skips applied-state writes.

`--runner terraform` uses `tofu` if present, otherwise `terraform`. The sample stacks use the `local` and `random` providers only. If neither binary is on `PATH`, the runner raises and the operator should stay on `simulate`.

| Stack | Depends on | Role |
| --- | --- | --- |
| `stacks/network` | — | Private VPC `10.42.0.0/16`, subnets, security group, encrypted volume |
| `stacks/cluster` | `network` | Local kind-style cluster; injects `vpc_id` from network outputs |
| `stacks/app` | `cluster` | Demo web deployment, service, private encrypted bucket |

Each stack has `stack.yaml` for the simulator and policy engine, plus Terraform that writes files under `.generated/`.

### Durable state and telemetry

SQLite is the default checkpoint backend. Postgres is optional:

```bash
python -m pip install 'iac-deepagent[postgres]'
export IAC_DEEPAGENT_CHECKPOINT_BACKEND=postgres
export IAC_DEEPAGENT_POSTGRES_URI=postgresql://user:pass@localhost:5432/iac
iac-deepagent run --dry-run --checkpoint-backend postgres
```

`status` and `list` construct settings with `checkpoint_backend="sqlite"`. `Settings` still overrides that value when `IAC_DEEPAGENT_CHECKPOINT_BACKEND` is set.

Every graph node and stack step opens an OpenTelemetry span: `iac.run`, `iac.graph.*`, `iac.planner.plan`, `iac.policy.review`, `iac.subagent.*`, `iac.stack.*`. The CLI exports to the console unless `--no-trace` is set. If `OTEL_EXPORTER_OTLP_ENDPOINT` or `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` is set, the runtime uses the OTLP/HTTP exporter instead of the console exporter.

## Execution lifecycle and recovery

![Execution lifecycle and recovery topology](docs/diagrams/state-and-recovery.svg)

Resume rules implemented in `DeepAgentRuntime.resume()`:

- Unknown `run_id` raises `KeyError`.
- Terminal catalog statuses `succeeded`, `rolled_back`, `rejected`, and `policy_blocked` return current status and do not continue the graph.
- A pending interrupt requires `Command(resume={"approved": ..., "comment": ..., "actor": ...})`. `resume` without `--approve` or `--reject` returns `awaiting_approval`.
- A crash or other unfinished node resumes with `graph.invoke(None, config)`, which retries the unfinished node. The apply ledger makes `staged_apply` idempotent.

```mermaid
sequenceDiagram
    actor Operator
    participant CLI as iac-deepagent CLI
    participant Runtime as DeepAgentRuntime
    participant Graph as LangGraph
    participant CP as SqliteSaver
    participant Catalog as RunCatalog

    Operator->>CLI: run --dry-run
    CLI->>Runtime: start()
    Runtime->>Catalog: create_run(run_id)
    Runtime->>Graph: invoke(initial, thread_id=run_id)
    Graph->>CP: checkpoint after plan
    Graph->>CP: checkpoint after policy_review
    Graph->>Catalog: status=awaiting_approval
    Graph->>Graph: interrupt() in human_approval
    Graph->>CP: persist interrupt
    Graph-->>CLI: run_id, awaiting_approval
    CLI-->>Operator: resume <run-id> --approve
    Note over Operator,CP: Process may exit; checkpoint remains durable
    Operator->>CLI: resume <run-id> --approve
    CLI->>Runtime: resume(run_id, approved=true)
    Runtime->>CP: load thread_id=run_id
    Runtime->>Graph: Command(resume={approved: true})
    Graph->>Graph: staged_apply then verify
    Graph->>CP: checkpoint terminal state
    Runtime-->>Operator: succeeded
```

## AWS Well-Architected Framework alignment

This repository is a local reference implementation of the six Well-Architected pillars. The mapping below records which implemented controls support each pillar.

| Pillar | Alignment in this codebase |
| --- | --- |
| Operational Excellence | Run IDs, `status` / `list`, node `history`, ADRs, CI dry-run and interrupt/resume, OpenTelemetry spans |
| Security | Policy gate before approval, HITL interrupt, no cloud credentials on the default path, private sample CIDRs and tags |
| Reliability | LangGraph checkpoints, apply ledger, crash resume, reverse-order rollback, fail-closed policy |
| Performance Efficiency | Deterministic planner, sequential apply only where the DAG requires it, SQLite for a single-operator control plane |
| Cost Optimization | Default simulator and `--dry-run` avoid cloud APIs and spend; Terraform path uses local providers only |
| Sustainability | Local simulation and dry-run avoid idle clusters and cloud resources during review and CI |

**Operational Excellence.** Operators address a run by ID. `history` records completed nodes. `.github/workflows/ci.yml` runs unit and policy tests on Python 3.11 and 3.12, lints the Agensi skill zip, and executes LiteLLM mock skill evals.

**Security.** `policy_review` runs before `human_approval`. The default stacks keep SSH and the Kubernetes API on `10.42.0.0/16`. The repository contains sample infrastructure and synthetic demo data only.

**Reliability.** Checkpoints persist after each completed super-step. Mid-node crash recovery depends on the apply ledger because LangGraph re-enters an unfinished node. See [ADR 0001](docs/adr/0001-langgraph-checkpoints-for-long-iac-runs.md) and [ADR 0002](docs/adr/0002-human-in-the-loop-interrupts.md).

**Performance Efficiency.** Apply is sequential because `cluster` needs `network` outputs and `app` needs `cluster` outputs. SQLite is the default because the demo is a single-operator control plane. Concurrent multi-worker use should switch to Postgres.

**Cost Optimization.** `SimulationRunner` and `--dry-run` keep review and CI off cloud APIs. [ADR 0003](docs/adr/0003-simulation-first-local-runner.md) records that choice.

**Sustainability.** The same local path avoids provisioning throwaway clusters for documentation, tests, and approval drills.

## Failure modes, blast-radius controls, and recovery

| Failure mode | Detection | Blast-radius control | Recovery |
| --- | --- | --- | --- |
| Policy violation | `policy_review` high/critical finding | Graph ends `policy_blocked`; approval and apply never run | Fix stacks or fixtures; start a new run |
| Human rejection | `resume <run-id> --reject` | No stack apply | Start a new run if the change is still required |
| Interrupt wait | `interrupt()` in `human_approval` | Apply has not started | `iac-deepagent resume <run-id> --approve` |
| Crash during apply | `SimulatedCrash` or process death | Ledger records finished stacks; unfinished node is retried | `iac-deepagent resume <run-id>` |
| Verify failure | Missing outputs, missing state, or `--fail-verify` | `rollback` destroys applied stacks in reverse order | Inspect `error`; re-plan after the defect is fixed |
| Terraform binary missing | `--runner terraform` | No cloud call is attempted | Use `--runner simulate` or install `tofu` / `terraform` |
| Unknown run ID | `RunCatalog.get_run()` | No graph invoke | `iac-deepagent list` |
| Postgres extra missing | `--checkpoint-backend postgres` | Checkpointer refuses to open | `pip install 'iac-deepagent[postgres]'` and set `IAC_DEEPAGENT_POSTGRES_URI` |

CLI exit codes: `0` for success or a pending interrupt; `2` for `policy_blocked`, `rejected`, `rolled_back`, `failed`, or `crashed`.

## Quickstart, CLI walkthrough, and verification

```bash
python -m pip install -e .
iac-deepagent run --dry-run
iac-deepagent resume <run-id> --approve
```

The second command prints `run_id` and `status: awaiting_approval`. Pass that ID to the third command.

Unattended dry-run:

```bash
iac-deepagent run --dry-run --auto-approve
iac-deepagent demo
```

`demo` is equivalent to a dry-run with auto-approval and console tracing enabled.

### CLI reference

| Command | Purpose |
| --- | --- |
| `iac-deepagent run` | Start a run. Default runner is `simulate`. Default writes local simulated state; pass `--dry-run` to skip those writes. |
| `iac-deepagent run --dry-run` | Plan and pause for approval without writing stack state |
| `iac-deepagent run --dry-run --auto-approve` | Full dry-run without an interrupt |
| `iac-deepagent resume <run-id> --approve` | Answer a pending interrupt and continue |
| `iac-deepagent resume <run-id> --reject` | Reject the plan; status `rejected` |
| `iac-deepagent resume <run-id>` | Continue a crashed or unfinished run |
| `iac-deepagent status <run-id>` | Show checkpointed state; add `--json` for machine output |
| `iac-deepagent list` | List cataloged runs |
| `iac-deepagent policy <target>` | Evaluate stacks, Terraform, or plan JSON. `--format text\|json\|sarif`. Exit `2` on high/critical findings |
| `iac-deepagent demo` | Dry-run with auto-approval |

`run` flags: `--dry-run`, `--auto-approve`, `--runner simulate|terraform`, `--policy-fixture passing|failing`, `--fail-verify <stack>`, `--crash-after <stack>`, `--run-id <id>`, `--work-dir <path>`, `--stacks-dir <path>`, `--trace/--no-trace`, `--checkpoint-backend sqlite|postgres`.

Failure-injection drills:

```bash
iac-deepagent run --dry-run --auto-approve --policy-fixture failing
iac-deepagent run --auto-approve --crash-after network --run-id crash-demo
iac-deepagent resume crash-demo
iac-deepagent run --auto-approve --fail-verify app
```

### Environment variables

| Variable | Role |
| --- | --- |
| `IAC_DEEPAGENT_ROOT` | Project root containing `stacks/` and `policies/` |
| `IAC_DEEPAGENT_HOME` | Work directory for checkpoints, catalog, and run state |
| `IAC_DEEPAGENT_CHECKPOINT_BACKEND` | `sqlite` (default) or `postgres` |
| `IAC_DEEPAGENT_POSTGRES_URI` | Postgres URI when the backend is `postgres` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | OTLP/HTTP trace export |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | Alternate OTLP traces endpoint |

### Tests

```bash
python -m pip install -e ".[dev]"
pytest
```

The suite covers planner, policy, graph, interrupt, rollback, telemetry, CLI, and skill-package checks:

| File | Coverage |
| --- | --- |
| `tests/test_planner_and_registry.py` | DAG order `network`, `cluster`, `app`; subagent stage assignment |
| `tests/test_policy.py` | 14-rule pack, plan JSON fixtures, SARIF 2.1.0, CLI policy exit codes |
| `tests/test_graph_transitions.py` | Happy-path `history`; reject skips apply |
| `tests/test_interrupt_resume.py` | Interrupt payload, resume after approval, status from a new runtime, crash resume |
| `tests/test_rollback.py` | Verify-failure rollback; successful apply writes local state |
| `tests/test_checkpoint_and_telemetry.py` | SQLite checkpoint persistence; required span names |
| `tests/test_cli.py` | CLI dry-run auto-approve; CLI interrupt and resume |
| `tests/test_skill_package.py` | Agensi zip lint; isolated standalone checker smoke tests |

## Repository layout

```text
.
├── .github/workflows/ci.yml
├── docs/adr/                      Architecture decision records
├── docs/diagrams/                 architecture.svg, state-and-recovery.svg
├── evals/                         LiteLLM skill evaluation harness
├── fixtures/passing/              Compliant policy fixtures and plan.json
├── fixtures/failing/              Non-compliant policy fixtures and plan.json
├── policies/rules.yaml            CKV_IAC_001–014
├── scripts/build_skill_zip.py     Agensi zip builder and linter
├── skills/iac-guardrails/         Distributable Agent Skill
├── stacks/network|cluster|app/    Sample stacks: stack.yaml + local Terraform
├── src/iac_deepagent/
│   ├── cli.py                     Typer CLI
│   ├── runtime.py                 Start, resume, status
│   ├── graph.py                   LangGraph topology
│   ├── checkpoint.py              SQLite / Postgres checkpointer factory
│   ├── store.py                   Run catalog and apply ledger
│   ├── telemetry.py               OpenTelemetry spans
│   ├── policy/                    Engine plus text, JSON, and SARIF reports
│   ├── agents/                    DeepPlanner and StackAgent
│   ├── nodes/                     Graph node implementations
│   └── stacks/                    Registry, simulator, Terraform runner
├── tests/
├── CODEOWNERS
├── LICENSE
└── pyproject.toml
```

## Agensi skill package

`skills/iac-guardrails/` is a self-contained Agent Skill for the same fail-closed workflow: `plan` → `policy_review` → `human_approval` → `staged_apply` → `verify` → `rollback`.

- `SKILL.md` carries the listing frontmatter, stage instructions, and prompt-injection resistance rules.
- `scripts/check_iac_policies.py` is a stdlib-only checker under 20 KB. Copy it alone and run it against a directory or plan JSON.
- `references/policy-catalog.md` and `templates/approval-request.md` document the 14 rules and the human approval checklist.

Build and lint the distributable zip:

```bash
python scripts/build_skill_zip.py --output dist/iac-guardrails-skill.zip
```

The linter requires root `SKILL.md` with `name` and `description`, rejects external URLs in `SKILL.md`, forbids binary extensions and vendored environments, and checks that every `scripts/` file stays under 20 KB and uses only the Python standard library.

## LiteLLM CI evaluations

Install the optional extra and run the deterministic mock harness:

```bash
python -m pip install -e ".[evals]"
python evals/run_skill_evals.py --mode mock
```

`--mode mock` uses `litellm.completion(..., mock_response=...)`, needs no provider keys, and checks five scenarios: fail-closed policy block, human approval gate, reverse-order rollback, prompt-injection resistance, and the cost/token budget guardrail. `--mode live --model openai/gpt-4o-mini --max-budget-usd 0.10` runs real completions when provider secrets are set. CI runs mock evals on pushes and pull requests; `workflow_dispatch` can select `live`.

## Architecture decisions

- [ADR 0001: LangGraph checkpoints for long IaC runs](docs/adr/0001-langgraph-checkpoints-for-long-iac-runs.md)
- [ADR 0002: Human-in-the-loop interrupts](docs/adr/0002-human-in-the-loop-interrupts.md)
- [ADR 0003: Simulation-first local runner](docs/adr/0003-simulation-first-local-runner.md)
- [ADR 0004: Policy gate before approval](docs/adr/0004-policy-gate-before-approval.md)

## License

MIT. See [LICENSE](LICENSE).

## Maintainer

**Eliú Díaz** ([@eliudiaz](https://github.com/eliudiaz))  
Founder & CTO at [D&DD Tech](https://www.dyddtech.com)

This repository is a public portfolio project. It uses only sample infrastructure and synthetic demo data.
