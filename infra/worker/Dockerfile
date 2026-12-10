# The CodeSPY worker process. Build from the repository root after generating the hashed requirements:
#   uv export --frozen --no-dev --package codespy-backend --format requirements-txt -o infra/worker/requirements.txt
#   docker build -f infra/worker/Dockerfile -t codespy-worker .
# Configuration is environment only (CODESPY_* and DATABASE_URL); nothing is baked into the image.
FROM python:3.12.12-slim@sha256:f3fa41d74a768c2fce8016b98c191ae8c1bacd8f1152870a3f9f87d350920b7c
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONNOUSERSITE=1 PYTHONPATH=/app CODESPY_OBJECT_ROOT=/tmp/codespy-objects
COPY infra/worker/requirements.txt /tmp/api-requirements.txt
RUN PIP_CONFIG_FILE=/dev/null pip install --disable-pip-version-check --no-cache-dir --require-hashes --only-binary=:all: --index-url https://pypi.org/simple -r /tmp/api-requirements.txt
WORKDIR /app
COPY backend/app /app/app
USER 65534:65534
# The admission step runs a sandbox with the docker CLI: the image needs it and a Docker socket or
# remote daemon, which is a deployment decision (see docs/acceptance/production-entrypoint.md).
ENTRYPOINT ["python", "-m", "app.worker_main"]
