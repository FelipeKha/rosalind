"""Command-line entry point for the EnronQA retrieval evaluation."""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import httpx

from rag_eval.config import (
    AccountSettings,
    EvaluationSettings,
    account_for_user,
    load_settings,
    required_env,
)
from rag_eval.control_plane import (
    ControlPlaneClient,
    ControlPlaneError,
    ControlPlaneSettings,
    provision_mail,
)
from rag_eval.corpus.match import match_sources
from rag_eval.corpus.prepare import prepare_enronqa
from rag_eval.corpus.resources import attach_resources
from rag_eval.diagnostics import (
    DiagnosticClient,
    DiagnosticError,
    DiagnosticSettings,
)
from rag_eval.events import EventLogger
from rag_eval.io import write_json
from rag_eval.mcp.client import McpSettings, open_connection
from rag_eval.messages import (
    CONVERTER_VERSION,
    MESSAGE_SOURCE,
    MaterializedMessage,
    materialize_messages,
)
from rag_eval.orchestrate import (
    IngestionError,
    PipelineSettings,
    execute_pipeline,
)
from rag_eval.plan import resolve_plan
from rag_eval.runs.execute import RunResult, RunSettings, execute_run
from rag_eval.runs.score import score_run
from rag_eval.runtime import (
    RuntimeUnavailable,
    ensure_shared_services,
)
from rag_eval.seeding.jmap import JmapClient, JmapError, JmapSettings
from rag_eval.seeding.seed import (
    SeedResult,
    seed_materialized,
    seed_stalwart,
)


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


def _jmap_settings(
    settings: EvaluationSettings, account: AccountSettings
) -> JmapSettings:
    return JmapSettings(
        session_url=settings.jmap_session_url,
        mailbox=settings.jmap_mailbox,
        bearer_token=required_env(account.jmap_token_env),
    )


def _mcp_settings(
    settings: EvaluationSettings, account: AccountSettings
) -> McpSettings:
    return McpSettings(
        url=settings.mcp_url,
        bearer_token=required_env(account.mcp_token_env),
        timeout=settings.mcp_timeout,
    )


def _control_plane_settings(
    settings: EvaluationSettings, account: AccountSettings
) -> ControlPlaneSettings:
    return ControlPlaneSettings(
        base_url=settings.control_plane_base_url,
        bearer_token=required_env(account.control_token_env),
        timeout=settings.control_plane_timeout,
    )


def _diagnostic_settings(
    settings: EvaluationSettings, account: AccountSettings
) -> DiagnosticSettings:
    return DiagnosticSettings(
        database_url=required_env(account.diagnostic_database_url_env),
        source_account_id=account.source_account_id,
    )


def _keycloak_probe(issuer: str) -> Any:
    def probe() -> object:
        response = httpx.get(
            issuer.rstrip("/") + "/.well-known/openid-configuration",
            timeout=5.0,
        )
        response.raise_for_status()
        return response.json()

    return probe


def _mcp_probe(settings: McpSettings) -> Any:
    def probe() -> object:
        async def check() -> None:
            async with open_connection(settings) as connection:
                tools = {tool["name"] for tool in await connection.list_tools()}
                if "search_emails" not in tools:
                    raise RuntimeError("MCP search_emails tool is unavailable")

        asyncio.run(check())
        return True

    return probe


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


def _configured_account(settings: EvaluationSettings, name: str) -> AccountSettings:
    try:
        return settings.accounts[name]
    except KeyError as exc:
        raise ValueError(f"unknown account {name!r}") from exc


def _command_seed(args: argparse.Namespace) -> int:
    settings = load_settings(Path(args.config))
    account = _configured_account(settings, args.account)
    jmap = _jmap_settings(settings, account)
    with JmapClient(jmap) as client:
        result = seed_stalwart(
            Path(args.mapping),
            Path(args.state),
            Path(args.raw_corpus),
            client,
            source_user=account.enron_user,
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
    settings = load_settings(Path(args.config))
    account = _configured_account(settings, args.account)
    run_settings = RunSettings(
        mode=args.mode,
        limit=args.limit,
        depth=args.depth,
        max_pages=args.max_pages,
        tag=args.tag,
    )
    async with open_connection(_mcp_settings(settings, account)) as connection:
        result = await execute_run(
            connection,
            queries_path=Path(args.queries),
            state_path=Path(args.state),
            run_dir=Path(args.run_dir),
            settings=run_settings,
            split=args.split,
            mailbox=account.enron_user,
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
    query_ids: set[str] | None,
    revision: str | None,
    dataset_manifest: Path,
    provenance: dict[str, str] | None = None,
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
                query_ids=query_ids,
                metadata={
                    "application_revision": revision or _revision(),
                    "dataset_manifest": str(dataset_manifest),
                    "event_log": "events.jsonl",
                    **(provenance or {}),
                },
            )

    return asyncio.run(run())


def _command_materialize_messages(args: argparse.Namespace) -> int:
    settings = load_settings(Path(args.config))
    dataset = Path(args.dataset)
    if not args.all and not args.document_id:
        raise ValueError("pass --all or at least one --document-id")
    result = materialize_messages(
        dataset,
        settings.messages_directory,
        document_ids=None if args.all else set(args.document_id),
        force=args.force,
    )
    print(
        f"messages created {result.created}; reused {result.reused}; "
        f"regenerated {result.regenerated}; failed {result.failed}"
    )
    for failure in result.failures:
        print(f"{failure.document_id}: {failure.reason}", file=sys.stderr)
    return 1 if result.failed else 0


def _command_evaluate(args: argparse.Namespace) -> int:
    settings = load_settings(Path(args.config))
    try:
        planned = settings.plans[args.plan]
    except KeyError as exc:
        raise ValueError(f"unknown plan {args.plan!r}") from exc
    account = account_for_user(settings, planned.account)
    dataset = Path(args.dataset)
    run_dir = Path(args.run_dir)
    logger = EventLogger(
        run_dir / "events.jsonl",
        run_id=uuid.uuid4().hex,
        plan_id=planned.id,
        quiet=args.quiet,
        verbose=args.verbose,
    )
    _ensure_prepared(
        dataset,
        Path(args.enronqa_input) if args.enronqa_input else None,
        tuple(args.splits.split(",")),
    )
    mapping = dataset / "source-mapping.csv"
    state = dataset / "identifiers.csv"
    queries = dataset / "queries.jsonl"
    qrels = dataset / "qrels.tsv"
    if planned.source != MESSAGE_SOURCE:
        if not args.raw_corpus:
            raise ValueError(
                "--raw-corpus is required for original-enron message plans"
            )
        if not mapping.is_file():
            match_sources(dataset, Path(args.raw_corpus))

    try:
        resolved = resolve_plan(planned, dataset_dir=dataset)
    except Exception as exc:
        logger.emit(
            "plan.resolve",
            "failed",
            outcome="failed",
            level="error",
            message=f"plan validation failed: {type(exc).__name__}",
        )
        raise
    source_user = resolved.account
    selected_document_ids = frozenset({resolved.target_document_id})
    selected_query_ids = frozenset(resolved.query_ids)
    resolved_payload = resolved.as_json()
    materialized: MaterializedMessage | None = None
    if resolved.message_source == MESSAGE_SOURCE:
        logger.emit(
            "messages.materialize",
            "started",
            message="validating reconstructed EnronQA message cache",
        )
        outcome = materialize_messages(
            dataset,
            settings.messages_directory,
            document_ids=set(selected_document_ids),
            force=args.force_materialize,
        )
        if outcome.failed or not outcome.messages:
            detail = "; ".join(
                f"{failure.document_id}: {failure.reason}"
                for failure in outcome.failures
            )
            logger.emit(
                "messages.materialize",
                "failed",
                outcome="failed",
                level="error",
                message="could not materialize the selected message",
            )
            raise ValueError(f"message materialization failed: {detail}")
        materialized = outcome.messages[0]
        resolved_payload.update(
            {
                "converter_version": CONVERTER_VERSION,
                "generated_message_sha256": materialized.generated_sha256,
            }
        )
        logger.emit(
            "messages.materialize",
            "succeeded",
            message=(
                f"message ready ({outcome.created} created, {outcome.reused} reused, "
                f"{outcome.regenerated} regenerated)"
            ),
        )
    write_json(run_dir / "resolved-plan.json", resolved_payload)
    logger.emit(
        "plan.resolve",
        "succeeded",
        message=(
            f"resolved {resolved.id}: one account, one target email, "
            f"{len(resolved.query_ids)} query(ies)"
        ),
        details={"emails": resolved.emails, "queries": len(resolved.query_ids)},
    )

    run_settings = RunSettings(
        mode=args.mode,
        limit=args.limit,
        depth=args.depth,
        max_pages=args.max_pages,
        tag=args.tag,
    )
    jmap = _jmap_settings(settings, account)
    mcp_settings = _mcp_settings(settings, account)
    diagnostic_settings = _diagnostic_settings(settings, account)
    diagnostic = DiagnosticClient(diagnostic_settings)
    control_settings = _control_plane_settings(settings, account)
    for value in (
        jmap.bearer_token,
        mcp_settings.bearer_token,
        control_settings.bearer_token,
        diagnostic_settings.database_url,
    ):
        logger.register_secret(value)

    def seed() -> SeedResult:
        with JmapClient(jmap) as client:
            if materialized is not None:
                return seed_materialized(
                    [materialized],
                    state,
                    client,
                    batch_size=args.batch_size,
                    delay_seconds=args.delay_seconds,
                )
            return seed_stalwart(
                mapping,
                state,
                Path(args.raw_corpus),
                client,
                source_user=source_user,
                document_ids=set(selected_document_ids),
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
            split=resolved.split,
            mailbox=source_user,
            query_ids=set(selected_query_ids),
            revision=args.revision,
            dataset_manifest=dataset / "manifest.json",
            provenance=(
                {
                    "converter_version": CONVERTER_VERSION,
                    "generated_message_sha256": materialized.generated_sha256,
                    "message_source": MESSAGE_SOURCE,
                }
                if materialized is not None
                else None
            ),
        )

    with ControlPlaneClient(control_settings) as control_plane:
        probes: list[tuple[str, Any]] = [
            ("control-plane", control_plane.health),
            ("mcp", _mcp_probe(mcp_settings)),
        ]
        issuer = settings.runtime.keycloak_issuer
        if issuer:
            probes.append(("keycloak", _keycloak_probe(str(issuer))))
        ensure_shared_services(settings.runtime, probes, logger=logger)

        logger.emit(
            "account.provision",
            "started",
            message="ensuring isolated mail environment",
        )
        try:
            provision_mail(
                control_plane,
                timeout_seconds=args.mail_timeout,
                poll_seconds=min(args.poll_seconds, 2.0),
            )
        except Exception as exc:
            logger.emit(
                "account.provision",
                "failed",
                outcome="failed",
                level="error",
                message=f"mail provisioning failed: {type(exc).__name__}",
            )
            raise
        logger.emit(
            "account.provision",
            "succeeded",
            message="mail environment ready",
        )

        result = execute_pipeline(
            mapping_path=mapping,
            state_path=state,
            queries_path=queries,
            qrels_path=qrels,
            run_dir=run_dir,
            settings=PipelineSettings(
                source_user=source_user,
                split=resolved.split,
                selected_document_ids=selected_document_ids,
                selected_query_ids=selected_query_ids,
                ingestion_timeout_seconds=args.ingestion_timeout,
                ingestion_prepare_timeout_seconds=args.preparation_timeout,
                poll_seconds=args.poll_seconds,
            ),
            seed=seed,
            control_plane=control_plane,
            diagnostic=diagnostic,
            benchmark=benchmark,
            logger=logger,
        )
    logger.emit(
        "report.write",
        "succeeded",
        message=f"report written to {result.score.report_path}",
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
    seed.add_argument("--account", required=True)
    seed.add_argument("--config", required=True, type=Path)
    seed.add_argument("--dry-run", action="store_true")
    seed.add_argument("--batch-size", type=int, default=100)
    seed.add_argument("--delay-seconds", type=float, default=0.0)
    seed.set_defaults(handler=_command_seed)

    run = subparsers.add_parser(
        "run", help="execute queries through the Rosalind MCP endpoint"
    )
    run.add_argument("--config", required=True, type=Path)
    run.add_argument("--account", required=True)
    run.add_argument("--queries", required=True, type=Path)
    run.add_argument("--state", required=True, type=Path)
    run.add_argument("--run-dir", required=True, type=Path)
    run.add_argument("--mode", default="hybrid")
    run.add_argument("--limit", type=int, default=25)
    run.add_argument("--depth", type=int, default=20)
    run.add_argument("--max-pages", type=int, default=4)
    run.add_argument("--tag", default="rag-eval")
    run.add_argument("--split")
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

    materialize = subparsers.add_parser(
        "materialize-messages",
        help="build cached reconstructed RFC 5322 messages from EnronQA",
    )
    materialize.add_argument("--config", required=True, type=Path)
    materialize.add_argument("--dataset", required=True, type=Path)
    materialize.add_argument("--all", action="store_true")
    materialize.add_argument("--document-id", action="append")
    materialize.add_argument("--force", action="store_true")
    materialize.set_defaults(handler=_command_materialize_messages)

    evaluate = subparsers.add_parser(
        "evaluate",
        help="seed, ingest, run, and score one named EnronQA plan end to end",
    )
    evaluate.add_argument("--config", required=True, type=Path)
    evaluate.add_argument("--plan", required=True, help="named plan in the config")
    evaluate.add_argument("--dataset", required=True, type=Path)
    evaluate.add_argument("--enronqa-input", type=Path)
    evaluate.add_argument("--splits", default="dev,test")
    evaluate.add_argument("--raw-corpus", type=Path)
    evaluate.add_argument("--force-materialize", action="store_true")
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
    evaluate.add_argument("--mail-timeout", type=float, default=600.0)
    evaluate.add_argument("--quiet", action="store_true")
    evaluate.add_argument("--verbose", action="store_true")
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
        RuntimeUnavailable,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
