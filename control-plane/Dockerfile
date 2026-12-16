# Control-plane worker and migrator image.
# Build from the repository root so the per-user service migrations and
# packages are available to the provisioning workflow:
#   docker build -f control-plane/Dockerfile .
FROM python:3.14-slim

WORKDIR /app

COPY contracts /app/contracts
COPY identity /app/identity
COPY control-plane /app/control-plane
COPY source-integration /app/source-integration
COPY content-processing /app/content-processing
COPY indexing /app/indexing

RUN pip install --no-cache-dir \
	/app/contracts \
	/app/identity \
	/app/control-plane \
	/app/source-integration \
	/app/content-processing \
	/app/indexing

RUN mkdir -p /app/migrations \
	&& cp -r /app/source-integration/migrations /app/migrations/source \
	&& cp -r /app/content-processing/migrations /app/migrations/content \
	&& cp -r /app/indexing/migrations /app/migrations/indexing

ENV ROSALIND_DB_CATALOG_ROOT=/app/migrations

WORKDIR /app/control-plane
ENTRYPOINT ["python", "-m", "rosalind_control_plane.adapters.inbound.worker"]
