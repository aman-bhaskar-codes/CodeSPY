#!/bin/bash
# EC2 user data (runs once, as root, at first boot). Waits for the bundle in S3, then starts the stack.
exec > >(tee -a /var/log/codespy-init.log) 2>&1
set -euxo pipefail
BUCKET=codespy-demo-402545554412
REGION=ap-south-1
export HOME=/root USER=root
apt-get update -y && apt-get install -y unzip curl
curl -fsSL https://awscli.amazonaws.com/awscli-exe-linux-aarch64.zip -o /tmp/awscli.zip
unzip -q /tmp/awscli.zip -d /tmp && /tmp/aws/install
until aws s3api head-object --bucket "$BUCKET" --key codespy-bundle.tgz --region "$REGION" >/dev/null 2>&1; do
  echo "waiting for codespy-bundle.tgz in s3://$BUCKET"; sleep 20
done
mkdir -p /opt/codespy
aws s3 cp "s3://$BUCKET/codespy-bundle.tgz" /tmp/codespy-bundle.tgz --region "$REGION"
tar xzf /tmp/codespy-bundle.tgz -C /opt/codespy
cd /opt/codespy && ./deploy/simple/setup.sh "$BUCKET"
