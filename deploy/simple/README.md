# One-box demo hosting (one week)

Everything runs on one EC2 server with Docker Compose. Teardown: terminate the instance, delete the bucket and the IAM role.

## 1. On your Mac: build the bundle
```
cd ~/CodeSPY
(cd frontend && npm ci && npm run build)
tar czf /tmp/codespy-bundle.tgz --exclude=node_modules --exclude=.git --exclude=.venv --exclude='__pycache__' \
  backend scripts infra/Dockerfile.api pyproject.toml uv.lock frontend/dist-vscode deploy/simple
```

## 2. AWS console (region Asia Pacific (Mumbai), signed in as you)
1. **S3 → Create bucket**: name `codespy-demo-402545554412`, region ap-south-1, keep "Block all public access" on, **Bucket Versioning: Enable**. Create.
2. **IAM → Roles → Create role**: trusted entity *AWS service* → *EC2*. Skip policies, name it `codespy-demo-ec2`, create. Open it → *Add permissions → Create inline policy → JSON*, paste `deploy/simple/ec2-role-policy.json`, name `app-bucket-only`, save.
3. **EC2 → Launch instance**: name `codespy-demo`; image **Ubuntu Server 24.04 LTS, 64-bit (Arm)**; type **t4g.small**; *Create new key pair* `codespy-demo` (RSA, .pem; it downloads); network: **Allow SSH from My IP**, **Allow HTTPS** and **Allow HTTP** from the internet; storage 20 GiB gp3; *Advanced details*: IAM instance profile `codespy-demo-ec2`, **Metadata response hop limit = 2**. Launch. Copy the **Public IPv4 address**.
   Do not stop the instance (the address changes); reboot is fine.

## 3. On your Mac: ship and start
```
chmod 400 ~/Downloads/codespy-demo.pem
scp -i ~/Downloads/codespy-demo.pem /tmp/codespy-bundle.tgz ubuntu@<IP>:~
ssh -i ~/Downloads/codespy-demo.pem ubuntu@<IP>
# on the server:
mkdir codespy && tar xzf codespy-bundle.tgz -C codespy && cd codespy
./deploy/simple/setup.sh codespy-demo-402545554412
```
It prints the site URL (`https://<ip-with-dashes>.sslip.io`) and the GitHub callback URL. First start takes about 5 minutes.

## 4. GitHub sign-in
Create a GitHub App (Settings → Developer settings), callback URL as printed, sign-in permissions only. On the server edit `deploy/simple/.env` (`GH_ID`, `GH_SECRET`), then `sudo docker compose up -d` in `deploy/simple`.

## Checks
`curl https://<host>/health/ready` returns 200; `sudo docker compose logs api` shows no secrets.
