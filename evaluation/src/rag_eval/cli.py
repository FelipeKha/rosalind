"""Command-line entry point for the EnronQA retrieval evaluation."""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
from pathlib import Path
from typing import Any

from rag_eval.config import load_toml, secret
from rag_eval.corpus.match import match_sources
from rag_eval.corpus.prepare import prepare_enronqa
from rag_eval.corpus.resources import attach_resources
from rag_eval.mcp.client import McpSettings, open_connection
from rag_eval.runs.execute import RunSettings, execute_run
from rag_eval.runs.score import score_run
from rag_eval.seeding.jmap import JmapClient, JmapSettings
from rag_eval.seeding.seed import seed_stalwart


def _revision() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _stalwart_settings(section: dict[str, Any]) -> JmapSettings:
    return JmapSettings(
        session_url=str(section["session_url"]),
        mailbox=str(section["mailbox"]),
        username=section.get("username"),
        password=secret(section, "password_env"),
        bearer_token=secret(section, "token_env"),
        account_id=section.get("account_id"),
    )


def _mcp_settings(section: dict[str, Any]) -> McpSettings:
    token = secret(section, "token_env")
    if not token:
        raise ValueError("configure mcp.token_env with an environment variable")
    return McpSettings(
        url=str(section["url"]),
        bearer_token=token,
        timeout=float(section.get("timeout_seconds", 120)),
    )


def _command_prepare(args: argparse.Namespace) -> int:
    splits = tuple(part.strip() for part in args.splits.split(",") if part.strip())
    result = prepare_enronqa(
        Path(args.input),
        Path(args.output),
        splits=splits,
    )
    print(
        f"prepared {result.documents} documents and {result.queries} queries "
        f"({result.duplicate_documents} duplicate rows, "
        f"{result.path_conflicts} path conflicts) in {result.output}"
    )
    return 0


def _command_match(args: argparse.Namespace) -> int:
    result = match_sources(
        Path(args.dataset),
        Path(args.raw_corpus),
        output=Path(args.output) if args.output else None,
        min_overlap=args.min_overlap,
    )
    print(
        f"matched {result.matched}; unmatched {result.unmatched}; "
        f"ambiguous {result.ambiguous}; content mismatch {result.content_mismatch}; "
        f"mapping: {result.mapping_path}"
    )
    return 0


def _command_attach_resources(args: argparse.Namespace) -> int:
    updated = attach_resources(Path(args.mapping), Path(args.resources))
    print(f"attached resource_id to {updated} mapping rows")
    return 0


def _command_seed(args: argparse.Namespace) -> int:
    config = load_toml(Path(args.config))
    settings = _stalwart_settings(config["stalwart"])
    with JmapClient(settings) as client:
        result = seed_stalwart(
            Path(args.mapping),
            Path(args.raw_corpus),
            client,
            source_user=args.source_user,
            dry_run=args.dry_run,
            batch_size=args.batch_size,
            delay_seconds=args.delay_seconds,
        )
    print(
        f"imported {result.imported}; existing {result.existing}; "
        f"would import {result.would_import}; skipped {result.skipped}; "
        f"failed {result.failed}"
    )
    return 1 if result.failed else 0


async def _execute(args: argparse.Namespace) -> None:
    config = load_toml(Path(args.config))
    settings = _mcp_settings(config["mcp"])
    run_settings = RunSettings(
        mode=args.mode,
        limit=args.limit,
        depth=args.depth,
        max_pages=args.max_pages,
        tag=args.tag,
    )
    async with open_connection(settings) as connection:
        result = await execute_run(
            connection,
            queries_path=Path(args.queries),
            mapping_path=Path(args.mapping),
            run_dir=Path(args.run_dir),
            settings=run_settings,
            split=args.split,
            mailbox=args.mailbox,
            max_queries=args.max_queries,
            metadata={
                "application_revision": args.revision or _revision(),
                "dataset_manifest": (
                    str(args.dataset_manifest) if args.dataset_manifest else None
                ),
            },
        )
    print(
        f"executed {result.queries_executed} queries; failed {result.queries_failed}; "
        f"unavailable targets {result.unavailable_targets}; run: {result.run_dir}"
    )


def _command_run(args: argparse.Namespace) -> int:
    asyncio.run(_execute(args))
    return 0


def _command_score(args: argparse.Namespace) -> int:
    result = score_run(
        Path(args.run),
        qrels_path=Path(args.qrels),
        queries_path=Path(args.queries),
    )
    print(
        f"evaluated {result.evaluated} queries; excluded {result.excluded}; "
        f"report: {result.report_path}"
    )
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rag-eval")
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser(
        "prepare-enronqa", help="build documents, queries, and target qrels"
    )
    prepare.add_argument("--input", required=True, type=Path)
    prepare.add_argument("--output", required=True, type=Path)
    prepare.add_argument("--splits", default="dev,test")
    prepare.set_defaults(handler=_command_prepare)

    match = subparsers.add_parser(
        "match-sources", help="match documents to original RFC 5322 files"
    )
    match.add_argument("--dataset", required=True, type=Path)
    match.add_argument("--raw-corpus", required=True, type=Path)
    match.add_argument("--output", type=Path)
    match.add_argument("--min-overlap", type=float, default=0.35)
    match.set_defaults(handler=_command_match)

    resources = subparsers.add_parser(
        "attach-resources",
        help="merge Rosalind resource IDs from an ingestion diagnostic CSV",
    )
    resources.add_argument("--mapping", required=True, type=Path)
    resources.add_argument("--resources", required=True, type=Path)
    resources.set_defaults(handler=_command_attach_resources)

    seed = subparsers.add_parser(
        "seed", help="import matched originals into an isolated Stalwart mailbox"
    )
    seed.add_argument("--mapping", required=True, type=Path)
    seed.add_argument("--raw-corpus", required=True, type=Path)
    seed.add_argument(
        "--source-user",
        required=True,
        help="EnronQA mailbox/user to import; one user per target account",
    )
    seed.add_argument("--config", required=True, type=Path)
    seed.add_argument("--dry-run", action="store_true")
    seed.add_argument("--batch-size", type=int, default=100)
    seed.add_argument("--delay-seconds", type=float, default=0.0)
    seed.set_defaults(handler=_command_seed)

    run = subparsers.add_parser(
        "run", help="execute queries through the Rosalind MCP endpoint"
    )
    run.add_argument("--config", required=True, type=Path)
    run.add_argument("--queries", required=True, type=Path)
    run.add_argument("--mapping", required=True, type=Path)
    run.add_argument("--run-dir", required=True, type=Path)
    run.add_argument("--mode", default="hybrid")
    run.add_argument("--limit", type=int, default=25)
    run.add_argument("--depth", type=int, default=20)
    run.add_argument("--max-pages", type=int, default=4)
    run.add_argument("--tag", default="rag-eval")
    run.add_argument("--split")
    run.add_argument(
        "--mailbox",
        help="EnronQA source_user whose mailbox the authenticated account contains",
    )
    run.add_argument("--max-queries", type=int)
    run.add_argument("--dataset-manifest", type=Path)
    run.add_argument("--revision")
    run.set_defaults(handler=_command_run)

    score = subparsers.add_parser(
        "score", help="calculate target metrics from a saved run and qrels"
    )
    score.add_argument("--run", required=True, type=Path)
    score.add_argument("--qrels", required=True, type=Path)
    score.add_argument("--queries", required=True, type=Path)
    score.set_defaults(handler=_command_score)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
