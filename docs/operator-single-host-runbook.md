# Single-host demo: runbook

One Graviton EC2 machine runs Postgres, the CodeSPY host process (API, agent, worker) and Caddy.
Invite-only GitHub App sign-in. This is a demo host, **not** the multi-tenant deployment: the process
holds the Docker socket, one database login serves the API and the worker, and objects live on the
machine's disk. Run it for the demo days and tear it down.

Files: `infra/hosted-single/` (`compose.yaml`, `Caddyfile`, `Dockerfile`, `roles.sql`,
`host.env.example`), `scripts/host_images.py`, `scripts/build_host_web.py`.

## What the owner does in AWS and GitHub (nothing here is done by the assistant)

1. **EC2:** `m7g.2xlarge`, Ubuntu 24.04 arm64, 200 GB gp3, region ap-south-1. Install Docker Engine and
   the compose plugin. No instance role is needed.
2. **Elastic IP** attached. The name is the IP with dots as dashes: `203.0.113.10` becomes
   `203-0-113-10.sslip.io`.
3. **Security group:** inbound 80 and 443 from anywhere, 22 from your address only. Nothing else: not
   5432, not 8000, **not 8011** (the extension gallery for the dev containers, which has no sign-in).
4. **Budget alert** on the account for a few dollars a day.
5. **GitHub App** (Settings, Developer settings): callback URL
   `https://<name>.sslip.io/api/v1/auth/github/callback`, expiring user tokens on, no permissions, not
   installable by others. Note the client id and generate a client secret.
6. Find the numeric GitHub id of each invited account (`gh api users/<login> --jq .id`).

## On the Mac

```bash
uv export --frozen --no-dev --package codespy-backend --format requirements-txt -o infra/worker/requirements.txt
docker build --platform linux/arm64 -f infra/hosted-single/Dockerfile \
  --build-arg DOCKER_CLI_IMAGE=docker@sha256:<digest of docker:cli, arm64> -t codespy-host:demo .
python scripts/build_host_web.py --out work/host-web
python scripts/host_images.py pack --out work/host-images \
  --image CODESPY_ADMISSION_IMAGE=<admission image id> \
  --image CODESPY_SOURCE_READER_IMAGE=<source reader image id> \
  --image AGENT_SANDBOX_IMAGE=codespy-dev-universal:dev \
  --image AGENT_PREVIEW_BROWSER_IMAGE=codespy-preview-browser:local \
  --image AGENT_BROWSER_ACTIONS_IMAGE=codespy-preview-actions:local
cp docker/preview-actions/seccomp.json work/host-images/preview-actions-seccomp.json
docker save -o work/host-images/host.tar codespy-host:demo
```

Copy `work/host-web`, `work/host-images`, `infra/hosted-single` and `scripts/host_images.py` to the host
with `rsync`. The migrations are inside `codespy-host:demo`.

## On the host

```bash
sudo mkdir -p /srv/codespy/{postgres,sandbox,objects,gallery,caddy-data,web,images}
sudo chown 65534:65534 /srv/codespy/{sandbox,objects,gallery}
sudo rsync -a web/ /srv/codespy/web/ && sudo rsync -a images/ /srv/codespy/images/
docker load -i /srv/codespy/images/host.tar
python3 host_images.py load --dir /srv/codespy/images   # prints the image lines for host.env
cp host.env.example /srv/codespy/host.env && chmod 600 /srv/codespy/host.env   # fill every CHANGE_ME
cd infra/hosted-single
docker compose --env-file /srv/codespy/host.env up -d postgres
psql -h 127.0.0.1 -U codespy_admin -d codespy -v migrate_pw="'<pw>'" -v host_pw="'<pw>'" -f roles.sql
docker run --rm --network host --env-file /srv/codespy/host.env --entrypoint python \
  codespy-host:demo -m alembic -c /app/alembic.ini upgrade head
docker compose --env-file /srv/codespy/host.env up -d
```

The dev containers' editor server (`AGENT_VSCODE_SERVER_DIR`) must be present on the host if you want the
full editor in a session; see `docs/acceptance/dev-image.md`. The scanner and indexer operations are not
enabled on this host (`CODESPY_WORKER_OPERATIONS=admission`).

## Checks after start

- `curl -sI https://<name>.sslip.io/` returns 200 with the policy header; certificate issued by Caddy.
- `docker compose logs host` shows the worker starting and no settings error (the process names the
  missing setting and stops).
- Sign in with an invited account: it works. An uninvited account is refused and nothing is created.
- Create a session on an uploaded synthetic archive; the editor opens.

## Operate and tear down

- Logs: `docker compose logs -f host`. Backup: `pg_dump` from the postgres container to `/srv/codespy/backup`.
- Rotate: change a secret in `host.env`, `docker compose up -d host`.
- Tear down after the demo: `docker compose down`, snapshot or delete `/srv/codespy`, release the Elastic IP,
  terminate the instance, delete the GitHub App's client secret.

## Not verified

The compose file and the Caddyfile pass their tools' checks (`docker compose config`, `caddy validate`
with the pinned image). The example environment, filled in, is accepted by the host process's own
startup checks (`backend/tests/unit/test_host_env_example.py` keeps it so). Not verified: `compose up` on
Linux with host networking, a certificate from Caddy, a real GitHub sign-in, an upload through admission.

## Owner checklist (the owner runs AWS and holds every secret)

1. Instance (Graviton, ap-south-1), Elastic IP, security group open on 80 and 443 only (and 22 from your
   address), disk of at least 60 GB. Docker and the compose plugin installed. Note the Elastic IP.
2. GitHub App with the callback above; note its client id and secret and the numeric ids of invited accounts.
3. A Gemini API key from a billing-disabled project (the free tier lets Google use the content: synthetic
   repositories only).
4. On the Mac: the build steps above, then `rsync` to the host. Fill `host.env`; every `CHANGE_ME` is a
   value you generate or are issued (`openssl rand -base64 32` for the keys).
5. Run the host steps in order. Run the checks after start before inviting anyone. Tear down on 27 Dec.


## Rehearsal findings (2026-12-20, on the Mac, no AWS)

The image `codespy-host:demo` was built for arm64 and run against a throwaway Postgres 16 with
`roles.sql` and the migrations. What this found, all fixed in the files here:

- The migrations grant to `p2_api`, `p2_broker` and `p2_operator` without checking that they exist;
  `roles.sql` now creates them as inert, login-less roles. With them, `alembic upgrade head` reached
  `0066_agent_wakeup_delivery` (105 tables) as `codespy_migrate`.
- The migration refuses a database that is not on loopback: run it with the host network (as in
  step 55 above), never over a published port or another machine.
- The worker claims its workspace under `CODESPY_SANDBOX_ROOT` exclusively, so a container restart
  stopped on the previous start's marker. The host process now clears `admission/` and `analysis/`
  there at start. The source reader keeps its own ownership record tied to its image id: when you
  load a different source-reader image, remove `<sandbox root>/agent-source-reader` first (it
  refuses a foreign image on purpose).
- Behind the proxy the sign-in start answers a redirect; `/docs` exists on the process but Caddy only
  forwards `/api/*`, so it is not reachable from outside. Health is `/health/live` and
  `/health/ready` on the process (not routed by Caddy).

Not verified in the rehearsal: Caddy with a real certificate, a real sign-in, `/health/ready`, an
upload through admission, a session container started through the socket, `docker compose up` itself
(the Mac cannot run host networking the way the Linux host does).

Session container check (same day): from `codespy-host:demo` (non-root, read-only root, all
capabilities dropped, Docker socket and the sandbox root mounted at the same absolute path) the
dev-container sandbox started a per-session container from `codespy-sandbox:dev`, ran commands in
it as uid 65534 in `/workspace`, wrote a file that appeared in the mounted root, found no network
(an outbound fetch failed), and removed the container afterwards. This used a script, not the
full API. On the Mac the socket needed `--group-add 0`; on the Linux host use the `docker` group
id (`DOCKER_GID`). The universal dev image, the egress modes, previews and the editor server were
not exercised.
