# Build from the repository root so local shared packages are available:
#   docker build -f source-integration/Dockerfile .
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

WORKDIR /app

COPY contracts/pyproject.toml contracts/uv.lock /app/contracts/
COPY contracts/src /app/contracts/src
COPY identity/pyproject.toml identity/uv.lock /app/identity/
COPY identity/src /app/identity/src
COPY source-integration/pyproject.toml source-integration/uv.lock /app/source-integration/
COPY source-integration/src /app/source-integration/src

WORKDIR /app/source-integration
RUN uv sync --frozen --no-dev

ENV PATH="/app/source-integration/.venv/bin:$PATH"

CMD ["python", "-m", "rosalind_source_integration.adapters.inbound.worker"]
