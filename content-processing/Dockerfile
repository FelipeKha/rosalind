FROM python:3.14-slim

WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
COPY migrations ./migrations

RUN pip install --no-cache-dir .

CMD ["python", "-m", "rosalind_content_processing.adapters.inbound.worker"]
