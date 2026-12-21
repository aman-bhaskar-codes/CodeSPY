#!/usr/bin/env bash
# Read-only: checks tools and identity, validates the Terraform and writes a plan. Creates nothing in AWS.
set -euo pipefail
cd "$(dirname "$0")"
export AWS_PROFILE="${AWS_PROFILE:-codespy}"
for t in aws terraform docker; do command -v "$t" >/dev/null || { echo "MISSING: $t (brew install ${t/docker/--cask docker})"; exit 1; }; done
# `aws login` sessions are not readable by Terraform: export them as short-lived environment variables.
eval "$(aws configure export-credentials --profile "$AWS_PROFILE" --format env)"
unset AWS_PROFILE
echo "== identity (must NOT be root)"; ID=$(aws sts get-caller-identity --query Arn --output text); echo "$ID"
case "$ID" in *:root) echo "STOP: root credentials. Run: aws logout --profile codespy; aws login --profile codespy (as codespy-aman)"; exit 1;; esac
echo "== configured region"; aws configure get region || echo "(none; Terraform uses ap-south-1)"
echo "== docker"; docker version --format '{{.Server.Version}} {{.Server.Arch}}'
echo "== terraform"; terraform version | head -1
terraform init -input=false
terraform validate
terraform plan -input=false -no-color -out=tfplan 2>&1 | tee plan.txt | tail -40
echo; echo "Plan saved to plan.txt (no secrets in it). Nothing has been created."
