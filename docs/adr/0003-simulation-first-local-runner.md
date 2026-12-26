# ADR 0003: Simulation-first local runner

## Status

Accepted

## Context

A portfolio demo of multi-stack IaC must be runnable by anyone. Requiring AWS, GCP, or Azure credentials would hide the workflow behind billing, IAM, and network setup. Even a local kind cluster is optional: not every reviewer has Docker.

The repository still needs real Terraform/OpenTofu files so the stacks are inspectable and so a local-provider apply is possible when `terraform` or `tofu` is installed.

## Decision

Ship three dependent sample stacks (`network` -> `cluster` -> `app`) with both `stack.yaml` manifests and local-provider Terraform. Default the runtime to a simulation runner that:

- plans, applies, verifies, and destroys JSON state under the run directory
- never calls a cloud API
- supports `--dry-run` so apply does not write stack state
- supports failure injection (`--fail-verify`, `--crash-after`) for rollback and resume demos

`--runner terraform` uses OpenTofu or Terraform when those binaries exist. The sample configurations use the `local` and `random` providers only.

## Consequences

- The end-to-end demo has zero cloud bill and zero credentials.
- Policy, approval, checkpoint, verify, and rollback behavior can be tested in CI without Docker or cloud accounts.
- Simulation is not a substitute for a real provider integration test; it is the portable control-plane demo.
- Terraform files remain the source of truth for reviewers who want to inspect HCL, while `stack.yaml` gives the simulator and policy engine a structured resource model.
