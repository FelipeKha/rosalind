# Control-plane worker image. Migrations and provisioning run through Temporal
# activities; there is no operator CLI in the service.
FROM python:3.14-slim

WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
COPY migrations ./migrations
COPY scripts ./scripts
COPY alembic.ini ./

RUN pip install --no-cache-dir .

ENV ROSALIND_DB_CATALOG_ROOT=/app/migrations

ENTRYPOINT ["python", "-m", "rosalind_control_plane.adapters.inbound.worker"]
