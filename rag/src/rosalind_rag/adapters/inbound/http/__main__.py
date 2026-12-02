"""Run the RAG API with uvicorn."""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "rosalind_rag.adapters.inbound.http.app:app",
        host=os.getenv("ROSALIND_RAG_HOST", "127.0.0.1"),
        port=int(os.getenv("ROSALIND_RAG_PORT", "8003")),
    )


if __name__ == "__main__":
    main()
