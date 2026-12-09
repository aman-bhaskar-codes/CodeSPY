#!/usr/bin/env bash
# Run on the server (Ubuntu 24.04 arm64) from the unpacked bundle:  ./deploy/simple/setup.sh <bucket>
set -euo pipefail
cd "$(dirname "$0")"
BUCKET="${1:?usage: setup.sh <s3-bucket-name>}"
if ! command -v docker >/dev/null; then
  sudo apt-get update -y && sudo apt-get install -y docker.io docker-compose-v2 openssl curl
  sudo usermod -aG docker "${USER:-root}" || true
fi
if [ ! -f /swapfile ]; then sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile; fi
TOKEN=$(curl -s -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')
IP=$(curl -s -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/public-ipv4)
if [ ! -f .env ]; then
  umask 077
  cat > .env <<ENV
SITE_HOST=${IP//./-}.sslip.io
BUCKET=$BUCKET
ADMIN_PW=$(openssl rand -hex 16)
MIG_PW=$(openssl rand -hex 16)
API_PW=$(openssl rand -hex 16)
BROKER_PW=$(openssl rand -hex 16)
GRANT_KEY=$(openssl rand -base64 32)
GH_ID=REPLACE_ME
GH_SECRET=REPLACE_ME
ENV
fi
chmod -R a+rX "$(dirname "$0")/../.."
# the recursive chmod above made .env readable by every user: only its owner may read it
chmod 600 .env
sudo docker compose up -d --build
echo; echo "Site: https://$(grep ^SITE_HOST .env | cut -d= -f2)"
echo "GitHub callback URL: https://$(grep ^SITE_HOST .env | cut -d= -f2)/api/v1/auth/github/callback"
