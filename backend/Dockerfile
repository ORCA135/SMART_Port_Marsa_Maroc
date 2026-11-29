# Backend image. Build context = repository root (needs intelligence/ and analytics/).
#   docker build -f backend/Dockerfile -t smartport-backend .
FROM python:3.14-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv

# libgomp is required by XGBoost / scikit-learn OpenMP builds.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements/ backend/requirements/
RUN pip install -r backend/requirements/base.txt -r backend/requirements/intelligence.txt

COPY pyproject.toml README.md ./
COPY backend/ backend/
COPY intelligence/ intelligence/
COPY analytics/ analytics/
COPY scripts/demo.py scripts/demo.py
RUN pip install --no-deps -e .

RUN useradd --create-home --uid 10001 smartport \
    && mkdir -p /srv/data && chown -R smartport /srv/data
USER smartport

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready', timeout=4).status == 200 else 1)"

# Apply migrations, then serve. Migrations are idempotent.
CMD ["sh", "-c", "alembic -c backend/alembic.ini upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
