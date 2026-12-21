# The CodeSPY API process. Build from the repository root after generating the hashed requirements:
#   uv export --frozen --no-dev --package codespy-backend --format requirements-txt -o infra/api/requirements.txt
#   docker build -f infra/api/Dockerfile -t codespy-api .
# Configuration is environment only (CODESPY_* and DATABASE_URL); nothing is baked into the image.
FROM python:3.12.12-slim@sha256:f3fa41d74a768c2fce8016b98c191ae8c1bacd8f1152870a3f9f87d350920b7c
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONNOUSERSITE=1 PYTHONPATH=/app CODESPY_OBJECT_ROOT=/tmp/codespy-objects
COPY infra/api/requirements.txt /tmp/api-requirements.txt
RUN PIP_CONFIG_FILE=/dev/null pip install --disable-pip-version-check --no-cache-dir --require-hashes --only-binary=:all: --index-url https://pypi.org/simple -r /tmp/api-requirements.txt
WORKDIR /app
COPY backend/app /app/app
USER 65534:65534
EXPOSE 8000
# The API only answers its own origin's host name, so the probe sends that Host header.
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s CMD ["python", "-c", "import os,sys,urllib.parse as u,urllib.request as r; h=u.urlsplit(os.environ.get('CODESPY_ORIGIN','http://localhost:5173')).hostname; q=r.Request('http://127.0.0.1:8000/health/live', headers={'Host': h}); sys.exit(0 if r.urlopen(q, timeout=2).status == 200 else 1)"]
ENTRYPOINT ["python", "-m", "uvicorn", "--factory", "app.main:create_app_from_env", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]
