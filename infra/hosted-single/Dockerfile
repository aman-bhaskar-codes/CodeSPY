# The single-host process (API + agent runtime + worker). Build on the Mac, from the repository root:
#   uv export --frozen --no-dev --package codespy-backend --format requirements-txt -o infra/worker/requirements.txt
#   docker build -f infra/hosted-single/Dockerfile --platform linux/arm64 \
#     --build-arg DOCKER_CLI_IMAGE=docker@sha256:<pinned digest of the docker:cli image> \
#     -t codespy-host:demo .
# Nothing is baked in: configuration is environment only. The container talks to the host's Docker
# daemon through the mounted socket to start the per-session containers, so the host is trusted
# with that daemon: run it only on the dedicated demo machine.
ARG DOCKER_CLI_IMAGE
FROM ${DOCKER_CLI_IMAGE} AS docker-cli

FROM python:3.12.12-slim@sha256:f3fa41d74a768c2fce8016b98c191ae8c1bacd8f1152870a3f9f87d350920b7c
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONNOUSERSITE=1 PYTHONPATH=/app
COPY infra/worker/requirements.txt /tmp/requirements.txt
RUN PIP_CONFIG_FILE=/dev/null pip install --disable-pip-version-check --no-cache-dir --require-hashes --only-binary=:all: --index-url https://pypi.org/simple -r /tmp/requirements.txt
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
WORKDIR /app
COPY backend/app /app/app
COPY backend/alembic /app/alembic
COPY backend/alembic.ini /app/alembic.ini
USER 65534:65534
ENTRYPOINT ["python", "-m", "app.host_main"]
