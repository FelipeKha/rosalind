# Build from the repository root so local shared packages are available:
#   docker build -f indexing/Dockerfile .
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

WORKDIR /app

COPY contracts/pyproject.toml contracts/uv.lock /app/contracts/
COPY contracts/src /app/contracts/src
COPY identity/pyproject.toml identity/uv.lock /app/identity/
COPY identity/src /app/identity/src
COPY indexing/pyproject.toml indexing/uv.lock /app/indexing/
COPY indexing/src /app/indexing/src
COPY indexing/assets /app/indexing/assets

WORKDIR /app/indexing
RUN uv sync --frozen --no-dev

ENV PATH="/app/indexing/.venv/bin:$PATH"

CMD ["python", "-m", "rosalind_indexing.adapters.inbound.worker"]
