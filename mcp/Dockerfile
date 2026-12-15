# Build from the repository root so local shared packages are available:
#   docker build -f mcp/Dockerfile .
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

WORKDIR /app

COPY contracts/pyproject.toml contracts/uv.lock /app/contracts/
COPY contracts/src /app/contracts/src
COPY identity/pyproject.toml identity/uv.lock /app/identity/
COPY identity/src /app/identity/src
COPY mcp/pyproject.toml mcp/uv.lock /app/mcp/
COPY mcp/src /app/mcp/src

WORKDIR /app/mcp
RUN uv sync --frozen --no-dev

ENV PATH="/app/mcp/.venv/bin:$PATH"
EXPOSE 8004

CMD ["python", "-m", "rosalind_mcp.adapters.inbound.http"]
