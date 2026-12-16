# Build from the repository root so local shared packages are available:
#   docker build -f content-processing/Dockerfile .
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

WORKDIR /app

COPY contracts/pyproject.toml contracts/uv.lock /app/contracts/
COPY contracts/src /app/contracts/src
COPY identity/pyproject.toml identity/uv.lock /app/identity/
COPY identity/src /app/identity/src
COPY content-processing/pyproject.toml content-processing/uv.lock /app/content-processing/
COPY content-processing/src /app/content-processing/src

WORKDIR /app/content-processing
RUN uv sync --frozen --no-dev

ENV PATH="/app/content-processing/.venv/bin:$PATH"

CMD ["python", "-m", "rosalind_content_processing.adapters.inbound.worker"]
