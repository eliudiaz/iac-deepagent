# Policy catalog

Fourteen fail-closed rules. High and critical findings block apply.

## CKV_IAC_001 — SSH must not be open to the world

- Severity: high
- Detects: security-group ingress on port 22 from `0.0.0.0/0` or `::/0`
- Remediation: restrict SSH to a private CIDR or a bastion security group

## CKV_IAC_002 — Required ownership tags

- Severity: high
- Detects: taggable resources missing `owner`, `environment`, or `project`
- Remediation: add the three required tags to every taggable resource

## CKV_IAC_003 — Encryption at rest

- Severity: high
- Detects: volumes, buckets, disks, or databases with encryption disabled
- Remediation: set `encrypted=true` or the provider equivalent

## CKV_IAC_004 — No privileged containers

- Severity: critical
- Detects: `privileged=true` or `host_network=true`
- Remediation: drop privileged mode and host networking

## CKV_IAC_005 — VPC CIDRs must be private

- Severity: high
- Detects: VPC or subnet CIDRs outside RFC1918 space
- Remediation: use a private CIDR such as `10.42.0.0/16`

## CKV_IAC_006 — Kubernetes API must not be public

- Severity: critical
- Detects: port 6443 open to the world
- Remediation: limit API access to private CIDRs or a controlled bastion

## CKV_IAC_007 — Public object storage is forbidden

- Severity: high
- Detects: bucket ACL `public-read` or `public-read-write`
- Remediation: set the ACL to `private` and use explicit grants if needed

## CKV_IAC_008 — IAM policies must not use wildcard actions or resources

- Severity: critical
- Detects: `Action=*` or `Resource=*`
- Remediation: list the exact actions and resource ARNs required

## CKV_IAC_009 — Databases must not be publicly exposed

- Severity: critical
- Detects: ports 3306, 5432, or 6379 open to the world, or `publicly_accessible=true`
- Remediation: keep databases private and disable public accessibility

## CKV_IAC_010 — Object storage must enable versioning, encryption, and logging

- Severity: high
- Detects: buckets missing versioning, server-side encryption, or logging
- Remediation: enable all three controls on every bucket

## CKV_IAC_011 — Plaintext secrets are forbidden in IaC

- Severity: critical
- Detects: password, token, API key, or cloud secret values embedded in manifests or Terraform
- Remediation: move secrets to a secret manager and reference them at apply time

## CKV_IAC_012 — Production stateful resources require deletion protection

- Severity: high
- Detects: production databases, volumes, or buckets without `deletion_protection=true`
- Remediation: enable deletion protection on production stateful resources

## CKV_IAC_013 — Wildcard security-group rules on critical ports are forbidden

- Severity: high
- Detects: world-open ingress or egress on critical ports, port 0, or protocol `-1`/`all`
- Remediation: replace wildcard rules with least-privilege ports and CIDRs

## CKV_IAC_014 — Unexpected destructive or drift actions in plan JSON

- Severity: high
- Detects: plan `delete` or replace actions, or `resource_drift`, unless the plan is an approved destroy
- Remediation: investigate the destroy or drift, then re-plan; do not apply unexpected deletes
