# Hosting the API on AWS (owner steps)

The API image and its settings are built and tested locally (`infra/Dockerfile.api`, `backend/app/main.py`, `backend/app/hosted_settings.py`). Nothing here has been run against a real AWS account. The AWS steps are done by the owner.

## What the image runs

`uvicorn app.main:build_app --factory` on port 8000. It reads the environment only and contacts nothing at start. `/health/live` answers when the process is up. `/health/ready` answers 200 only when PostgreSQL answers and the bucket has versioning enabled, otherwise 503. The app accepts only the Host header of `CODESPY_ORIGIN`.

## Environment

| Variable | Meaning | Source |
|---|---|---|
| `CODESPY_DATABASE_URL` | `postgresql+asyncpg://user:password@host:5432/db` | Secrets Manager |
| `CODESPY_ORIGIN` | public HTTPS origin, no path, for example `https://app.example.com` | task definition |
| `AWS_REGION` | for example `ap-south-1` | task definition |
| `CODESPY_BUCKET` | S3 bucket, versioning on | task definition |
| `CODESPY_GITHUB_CLIENT_ID`, `CODESPY_GITHUB_CLIENT_SECRET` | GitHub App sign-in | Secrets Manager |
| `CODESPY_GRANT_KEY` | base64 of 32 random bytes (`openssl rand -base64 32`) | Secrets Manager |
| `CODESPY_GRANT_KEY_ID` | label of that key, default `grant-1` | optional |
| `CODESPY_QUEUE_URL`, `CODESPY_LOG_LEVEL`, `CODESPY_PORT` | optional | |

The task role needs S3 read, write and versioning-read on that bucket only. Do not give it other S3 or any IAM rights.

## Order

1. Domain and ACM certificate (the app refuses HTTP origins when hosted).
2. RDS PostgreSQL 16 with the `vector` extension; a migration user and a separate application user (the application user gets its grants from the migrations; run `alembic upgrade head` once with the migration user, from this image: `alembic -c /srv/alembic.ini upgrade head` with the migration URL).
3. S3 bucket: versioning on, block public access, default encryption, lifecycle rule for retention (30 days for uploaded samples).
4. ECR repository, push `codespy-api`; ECS Fargate service behind an Application Load Balancer (HTTPS listener, health check path `/health/live` with the Host header of the origin, or use `/health/ready` from the load balancer only if you want unready tasks removed).
5. Secrets Manager entries injected as task environment variables.
6. GitHub App: callback URL `<origin>/api/v1/auth/github/callback`.
7. CloudWatch log group and alarms on 5xx and unready tasks.

## Not covered by this

- The background worker (queue consumer and analysis jobs) has no hosted entry point yet.
- The agent runtime used in the demo is the local one; a hosted agent needs the hosted sandbox tier and key management, which are not built.
- The front end build is not hosted by this image (serve `frontend` build output from S3 behind CloudFront, same origin as the API or behind it).
