# Build from the repository root so the local identity package is available:
#   docker build -f jmap-gateway/Dockerfile .
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

WORKDIR /app

COPY identity/pyproject.toml identity/uv.lock /app/identity/
COPY identity/src /app/identity/src
COPY jmap-gateway/pyproject.toml jmap-gateway/uv.lock /app/jmap-gateway/
COPY jmap-gateway/src /app/jmap-gateway/src

WORKDIR /app/jmap-gateway
RUN uv sync --frozen --no-dev

ENV PATH="/app/jmap-gateway/.venv/bin:$PATH" \
    ROSALIND_JMAP_HOST=0.0.0.0 \
    ROSALIND_JMAP_PORT=8088

EXPOSE 8088
ENTRYPOINT ["rosalind-jmap-gateway"]
