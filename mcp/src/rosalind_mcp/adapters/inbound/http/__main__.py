"""Run the MCP connector with uvicorn."""

from __future__ import annotations

import uvicorn

from rosalind_mcp.config import settings


def main() -> None:
    settings.validate_settings()
    uvicorn.run(
        "rosalind_mcp.adapters.inbound.http.app:app",
        host=settings.host,
        port=settings.port,
    )


if __name__ == "__main__":
    main()
