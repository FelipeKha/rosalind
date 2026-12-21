"""Command-line entry point for the EnronQA retrieval evaluation."""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
from pathlib import Path
from typing import Any

from rag_eval.config import load_toml, secret
from rag_eval.control_plane import (
    ControlPlaneClient,
    ControlPlaneError,
    ControlPlaneSettings,
)
from rag_eval.corpus.match import match_sources
from rag_eval.corpus.prepare import prepare_enronqa
from rag_eval.corpus.resources import attach_resources
from rag_eval.diagnostics import (
    DiagnosticClient,
    DiagnosticError,
    DiagnosticSettings,
)
from rag_eval.mcp.client import McpSettings, open_connection
from rag_eval.orchestrate import (
    IngestionError,
    PipelineSettings,
    execute_pipeline,
)
from rag_eval.runs.execute import RunResult, RunSettings, execute_run
from rag_eval.runs.score import score_run
from rag_eval.seeding.jmap import JmapClient, JmapError, JmapSettings
from rag_eval.seeding.seed import SeedResult, seed_stalwart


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


def _control_plane_settings(section: dict[str, Any]) -> ControlPlaneSettings:
    token = secret(section, "token_env")
    if not token:
        raise ValueError(
            "configure control_plane.token_env with an environment variable"
        )
    return ControlPlaneSettings(
        base_url=str(section["base_url"]),
        bearer_token=token,
        timeout=float(section.get("timeout_seconds", 30)),
    )


def _diagnostic_settings(section: dict[str, Any]) -> DiagnosticSettings:
    database_url = secret(section, "database_url_env")
    if not database_url:
        raise ValueError(
            "configure diagnostic.database_url_env with a read-only database URL"
        )
    return DiagnosticSettings(
        database_url=database_url,
        source_account_id=str(section["source_account_id"]),
    )


def _command_prepare(args: argparse.Namespace) -> int:
    splits = tuple(part.strip() for part in args.splits.split(",") if part.strip())
    result = prepare_enronqa(Path(args.input), Path(args.output), splits=splits)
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
    updated = attach_resources(Path(args.state), Path(args.resources))
    print(f"attached resource_id to {updated} identifier rows")
    return 0


def _command_seed(args: argparse.Namespace) -> int:
    config = load_toml(Path(args.config))
    settings = _stalwart_settings(config["stalwart"])
    with JmapClient(settings) as client:
        result = seed_stalwart(
            Path(args.mapping),
            Path(args.state),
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
            state_path=Path(args.state),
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


def _ensure_prepared(
    dataset: Path, enronqa_input: Path | None, splits: tuple[str, ...]
) -> None:
    if all(
        (dataset / name).is_file()
        for name in ("documents.jsonl", "queries.jsonl", "qrels.tsv", "manifest.json")
    ):
        return
    if enronqa_input is None:
        raise ValueError(
            "prepared dataset is missing; pass --enronqa-input to create it"
        )
    prepare_enronqa(enronqa_input, dataset, splits=splits)


def _run_benchmark(
    *,
    mcp_settings: McpSettings,
    queries: Path,
    state: Path,
    run_dir: Path,
    run_settings: RunSettings,
    split: str,
    mailbox: str,
    revision: str | None,
    dataset_manifest: Path,
) -> RunResult:
    async def run() -> RunResult:
        async with open_connection(mcp_settings) as connection:
            return await execute_run(
                connection,
                queries_path=queries,
                state_path=state,
                run_dir=run_dir,
                settings=run_settings,
                split=split,
                mailbox=mailbox,
                metadata={
                    "application_revision": revision or _revision(),
                    "dataset_manifest": str(dataset_manifest),
                },
            )

    return asyncio.run(run())


def _command_evaluate(args: argparse.Namespace) -> int:
    config = load_toml(Path(args.config))
    dataset = Path(args.dataset)
    splits = tuple(args.splits.split(","))
    _ensure_prepared(
        dataset,
        Path(args.enronqa_input) if args.enronqa_input else None,
        splits,
    )
    mapping = dataset / "source-mapping.csv"
    if not mapping.is_file():
        match_sources(dataset, Path(args.raw_corpus))
    state = dataset / "identifiers.csv"
    queries = dataset / "queries.jsonl"
    qrels = dataset / "qrels.tsv"
    run_dir = Path(args.run_dir)
    run_settings = RunSettings(
        mode=args.mode,
        limit=args.limit,
        depth=args.depth,
        max_pages=args.max_pages,
        tag=args.tag,
    )
    stalwart = _stalwart_settings(config["stalwart"])
    mcp_settings = _mcp_settings(config["mcp"])
    diagnostic = DiagnosticClient(_diagnostic_settings(config["diagnostic"]))
    control_settings = _control_plane_settings(config["control_plane"])

    def seed() -> SeedResult:
        with JmapClient(stalwart) as client:
            return seed_stalwart(
                mapping,
                state,
                Path(args.raw_corpus),
                client,
                source_user=args.source_user,
                batch_size=args.batch_size,
                delay_seconds=args.delay_seconds,
            )

    def benchmark() -> RunResult:
        return _run_benchmark(
            mcp_settings=mcp_settings,
            queries=queries,
            state=state,
            run_dir=run_dir,
            run_settings=run_settings,
            split=args.split,
            mailbox=args.source_user,
            revision=args.revision,
            dataset_manifest=dataset / "manifest.json",
        )

    with ControlPlaneClient(control_settings) as control_plane:
        result = execute_pipeline(
            mapping_path=mapping,
            state_path=state,
            queries_path=queries,
            qrels_path=qrels,
            run_dir=run_dir,
            settings=PipelineSettings(
                source_user=args.source_user,
                split=args.split,
                ingestion_timeout_seconds=args.ingestion_timeout,
                ingestion_prepare_timeout_seconds=args.preparation_timeout,
                poll_seconds=args.poll_seconds,
            ),
            seed=seed,
            control_plane=control_plane,
            diagnostic=diagnostic,
            benchmark=benchmark,
        )
    print(
        f"status {result.status}; evaluated {result.score.evaluated} queries; "
        f"report: {result.score.report_path}"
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
    resources.add_argument("--state", required=True, type=Path)
    resources.add_argument("--resources", required=True, type=Path)
    resources.set_defaults(handler=_command_attach_resources)

    seed = subparsers.add_parser(
        "seed", help="import matched originals into an isolated Stalwart mailbox"
    )
    seed.add_argument("--mapping", required=True, type=Path)
    seed.add_argument("--state", required=True, type=Path)
    seed.add_argument("--raw-corpus", required=True, type=Path)
    seed.add_argument("--source-user", required=True)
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
    run.add_argument("--state", required=True, type=Path)
    run.add_argument("--run-dir", required=True, type=Path)
    run.add_argument("--mode", default="hybrid")
    run.add_argument("--limit", type=int, default=25)
    run.add_argument("--depth", type=int, default=20)
    run.add_argument("--max-pages", type=int, default=4)
    run.add_argument("--tag", default="rag-eval")
    run.add_argument("--split")
    run.add_argument("--mailbox")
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

    evaluate = subparsers.add_parser(
        "evaluate",
        help="seed, ingest, run, and score one EnronQA mailbox end to end",
    )
    evaluate.add_argument("--config", required=True, type=Path)
    evaluate.add_argument("--dataset", required=True, type=Path)
    evaluate.add_argument("--enronqa-input", type=Path)
    evaluate.add_argument("--splits", default="dev,test")
    evaluate.add_argument("--raw-corpus", required=True, type=Path)
    evaluate.add_argument("--source-user", required=True)
    evaluate.add_argument("--split", default="dev")
    evaluate.add_argument("--run-dir", required=True, type=Path)
    evaluate.add_argument("--mode", default="hybrid")
    evaluate.add_argument("--limit", type=int, default=25)
    evaluate.add_argument("--depth", type=int, default=20)
    evaluate.add_argument("--max-pages", type=int, default=4)
    evaluate.add_argument("--tag", default="rag-eval")
    evaluate.add_argument("--batch-size", type=int, default=100)
    evaluate.add_argument("--delay-seconds", type=float, default=0.0)
    evaluate.add_argument("--ingestion-timeout", type=float, default=900.0)
    evaluate.add_argument("--preparation-timeout", type=float, default=120.0)
    evaluate.add_argument("--poll-seconds", type=float, default=10.0)
    evaluate.add_argument("--revision")
    evaluate.set_defaults(handler=_command_evaluate)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except (
        OSError,
        ValueError,
        KeyError,
        ControlPlaneError,
        DiagnosticError,
        IngestionError,
        JmapError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
