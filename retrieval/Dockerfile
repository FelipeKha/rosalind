# Build from the repository root so local shared packages are available:
#   docker build -f retrieval/Dockerfile .
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

WORKDIR /app

COPY contracts/pyproject.toml contracts/uv.lock /app/contracts/
COPY contracts/src /app/contracts/src
COPY identity/pyproject.toml identity/uv.lock /app/identity/
COPY identity/src /app/identity/src
COPY retrieval/pyproject.toml retrieval/uv.lock /app/retrieval/
COPY retrieval/src /app/retrieval/src

WORKDIR /app/retrieval
RUN uv sync --frozen --no-dev

ENV PATH="/app/retrieval/.venv/bin:$PATH"
EXPOSE 8002

CMD ["python", "-m", "rosalind_retrieval.adapters.inbound.http"]
