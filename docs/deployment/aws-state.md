# AWS demo hosting: state, cost, redeploy, teardown

One-week demo on a single EC2 box (account 402545554412, region ap-south-1). API + frontend only; no hosted worker, agent runtime or sandbox (agent demo stays local). Tags project=codespy env=demo were not applied (console-created).

## Live
- URL: https://3-7-250-101.sslip.io (Caddy auto-HTTPS; `/health/ready` and `/` return 200 on 2026-12-02)
- Instance `i-0e362cf3b5fd585f3` (t4g.small, Ubuntu 26.04 arm64, 20 GiB, SG `launch-wizard-1`: 80/443 only)
- Public IP is not an Elastic IP: it changes on stop/start, and the sslip.io host and GitHub callback must then change.
- Stack in `/opt/codespy/deploy/simple` (docker compose: db pgvector pg16, init, api, caddy). Secrets in `/opt/codespy/deploy/simple/.env` on the box only.

## Billing resources
| Resource | Id | Approx cost |
|---|---|---|
| EC2 t4g.small | i-0e362cf3b5fd585f3 | ~USD 0.011/h (~2 USD/week) |
| EBS gp3 20 GiB | attached | <1 USD/week |
| Public IPv4 | auto-assigned | ~0.005 USD/h |
| S3 bucket (bundle + app objects) | codespy-demo-402545554412 | ~0 |
Total about 3-4 USD for the week, covered by credits.
Non-billing: IAM role + instance profile `codespy-demo-ec2` (inline `app-bucket-only`, managed `AmazonSSMManagedInstanceCore` for Session Manager shell).

## Access
Session Manager (Systems Manager, ap-south-1) to the instance; no SSH key pair, no access keys.

## GitHub sign-in (not configured)
Create a GitHub App with callback `https://3-7-250-101.sslip.io/api/v1/auth/github/callback`, put id/secret in `.env` (`GH_ID`, `GH_SECRET`), then `cd /opt/codespy/deploy/simple && sudo docker compose up -d`.

## Redeploy
Rebuild bundle (backend, scripts, infra/Dockerfile.api, pyproject.toml, uv.lock, README.md, frontend/dist-vscode (build with `npm --prefix frontend run build:ide`), deploy/simple), upload to `s3://codespy-demo-402545554412/codespy-bundle.tgz`, launch a new instance with the same role and user data (`deploy/simple/user-data.sh`). `setup.sh` now runs `chmod -R a+rX` first (a 700 directory broke the container user on first boot).

## Rollback
Terminate the instance and relaunch from the previous bundle; data lives in the instance's docker volume (demo only, not durable).

## Teardown (after one week)
1. Terminate `i-0e362cf3b5fd585f3`.
2. Empty and delete bucket `codespy-demo-402545554412`.
3. Delete role/instance profile `codespy-demo-ec2` (detach SSM policy, delete inline policy).
4. Delete security group `launch-wizard-1` if unused.
5. Confirm EC2/EBS/S3 lists are empty in ap-south-1.
