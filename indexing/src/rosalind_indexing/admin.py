"""Administrative entrypoints for indexing.

These start Temporal workflows; they never open the database directly, so the
same orchestration and fencing path is used as production traffic.

Usage:
    python -m rosalind_indexing.admin reindex --environment <uuid>
    python -m rosalind_indexing.admin activate --environment <uuid>
    python -m rosalind_indexing.admin reconcile --environment <uuid>
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import uuid
from collections.abc import Sequence
from typing import Any, cast

from temporalio.client import Client

from rosalind_indexing.config import settings


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rosalind-indexing-admin")
    sub = parser.add_subparsers(dest="command", required=True)

    reindex = sub.add_parser("reindex", help="backfill the configured profiles")
    reindex.add_argument("--environment", required=True, type=uuid.UUID)
    reindex.add_argument("--batch-size", type=int, default=50)
    reindex.add_argument("--wait", action="store_true")

    activate = sub.add_parser("activate", help="activate the configured profiles")
    activate.add_argument("--environment", required=True, type=uuid.UUID)
    activate.add_argument("--wait", action="store_true")

    reconcile = sub.add_parser("reconcile", help="report index inconsistencies")
    reconcile.add_argument("--environment", required=True, type=uuid.UUID)
    reconcile.add_argument("--wait", action="store_true")

    reprocess = sub.add_parser(
        "reprocess", help="reindex and optionally activate a new profile"
    )
    reprocess.add_argument("--environment", required=True, type=uuid.UUID)
    reprocess.add_argument("--migration-id", required=True, type=uuid.UUID)
    reprocess.add_argument("--batch-size", type=int, default=50)
    reprocess.add_argument("--no-activate", action="store_true")
    reprocess.add_argument("--wait", action="store_true")

    return parser


async def _start(
    workflow_type: str,
    payload: dict[str, object],
    *,
    workflow_id: str,
    wait: bool,
) -> None:
    client = await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
    )
    handle = await client.start_workflow(
        workflow_type,
        payload,
        id=workflow_id,
        task_queue=settings.maintenance_task_queue,
    )
    print(f"started {workflow_type} id={workflow_id}")
    if wait:
        result = await handle.result()
        if dataclasses.is_dataclass(result) and not isinstance(result, type):
            print(dataclasses.asdict(cast(Any, result)))
        else:
            print(result)


async def _run(args: argparse.Namespace) -> None:
    environment_id = str(args.environment)
    if args.command == "reindex":
        workflow_type = settings.reindex_workflow_type
        payload: dict[str, object] = {
            "environment_id": environment_id,
            "batch_size": args.batch_size,
        }
        workflow_id = f"indexing-reindex:{environment_id}:{uuid.uuid4()}"
    elif args.command == "activate":
        workflow_type = settings.activate_profiles_workflow_type
        payload = {"environment_id": environment_id}
        workflow_id = f"indexing-activate:{environment_id}:{uuid.uuid4()}"
    elif args.command == "reconcile":
        workflow_type = settings.reconcile_workflow_type
        payload = {"environment_id": environment_id}
        workflow_id = f"indexing-reconcile:{environment_id}:{uuid.uuid4()}"
    elif args.command == "reprocess":
        workflow_type = settings.reprocess_workflow_type
        payload = {
            "environment_id": environment_id,
            "migration_id": str(args.migration_id),
            "batch_size": args.batch_size,
            "activate": not args.no_activate,
        }
        workflow_id = f"reprocess:{environment_id}:{args.migration_id}"
    else:  # pragma: no cover - argparse enforces the choice
        raise ValueError(args.command)

    await _start(
        workflow_type,
        payload,
        workflow_id=workflow_id,
        wait=args.wait,
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    asyncio.run(_run(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
