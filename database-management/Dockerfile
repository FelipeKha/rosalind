# Placeholder migrator image. The release milestone expands it to bundle every
# service's migrations and the immutable release manifest, pinned by digest.
FROM python:3.14-slim

WORKDIR /app

COPY pyproject.toml ./
COPY src ./src

RUN pip install --no-cache-dir .

CMD ["rosalind-migrate", "version"]
