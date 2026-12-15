# Build from the repository root so local shared packages are available:
#   docker build -f rag/Dockerfile .
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

WORKDIR /app

COPY contracts/pyproject.toml contracts/uv.lock /app/contracts/
COPY contracts/src /app/contracts/src
COPY identity/pyproject.toml identity/uv.lock /app/identity/
COPY identity/src /app/identity/src
COPY rag/pyproject.toml rag/uv.lock /app/rag/
COPY rag/src /app/rag/src

WORKDIR /app/rag
RUN uv sync --frozen --no-dev

ENV PATH="/app/rag/.venv/bin:$PATH"
EXPOSE 8003

CMD ["python", "-m", "rosalind_rag.adapters.inbound.http"]
