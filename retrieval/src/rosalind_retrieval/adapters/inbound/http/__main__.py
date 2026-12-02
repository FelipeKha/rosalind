"""Run the retrieval API with uvicorn."""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "rosalind_retrieval.adapters.inbound.http.app:app",
        host=os.getenv("ROSALIND_RET_HOST", "127.0.0.1"),
        port=int(os.getenv("ROSALIND_RET_PORT", "8002")),
    )


if __name__ == "__main__":
    main()
