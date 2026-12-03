# Migrator image scaffold. The release milestone bundles every service's
# migrations under /app/migrations/<component_key> and the immutable release
# manifests under /app/releases, then pins the image by digest.
FROM python:3.14-slim

WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
COPY migrations ./migrations

RUN pip install --no-cache-dir .

ENV ROSALIND_DB_CATALOG_ROOT=/app/migrations

ENTRYPOINT ["rosalind-migrate"]
