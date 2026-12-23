FROM python:3.13-slim

ARG RELEASE_SHA=dev

LABEL org.opencontainers.image.title="portfolio-api" \
      org.opencontainers.image.revision="${RELEASE_SHA}" \
      org.opencontainers.image.description="Portfolio FastAPI application image."

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl postgresql-client \
    && rm -rf /var/lib/apt/lists/*

COPY backend/pyproject.toml /app/backend/pyproject.toml
COPY backend/README.md /app/backend/README.md
COPY backend/app /app/backend/app
COPY backend/migrations /app/backend/migrations
COPY tools/cv-importer/pyproject.toml /app/tools/cv-importer/pyproject.toml
COPY tools/cv-importer/src /app/tools/cv-importer/src
COPY tools/content-diff-native/python /app/tools/content-diff-native/python
COPY content /app/content
COPY schemas /app/schemas
COPY scripts /app/scripts
COPY ["rules/custom avatars", "/app/backend/app/custom_avatars"]

RUN python -m pip install --upgrade pip \
    && python -m pip install /app/tools/cv-importer /app/backend \
    && python -c "import portfolio_cv_importer"

RUN groupadd --system --gid 10001 portfolio \
    && useradd --system --uid 10001 --gid portfolio --no-create-home --shell /usr/sbin/nologin portfolio \
    && install -d -m 0750 -o portfolio -g portfolio /opt/portfolio/backups /opt/portfolio/assets

USER 10001:10001

EXPOSE 8000

WORKDIR /app/backend

CMD ["uvicorn", "app.main:application", "--host", "0.0.0.0", "--port", "8000"]
