"""``rosalind-migrate`` command entry point.

``validate-manifest`` and ``plan`` are implemented. ``status``, ``apply`` and
``resume`` arrive with the orchestration milestone; they will call the same
application services as the control plane, never a second migration path.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from rosalind_database_management.adapters.outbound.alembic_runner import (
    AlembicRevisionCatalog,
)
from rosalind_database_management.adapters.outbound.control_principals import (
    ControlPrincipalRegistry,
)
from rosalind_database_management.adapters.outbound.environment_catalog import (
    DirectoryEnvironmentCatalog,
)
from rosalind_database_management.application.manifest_loader import (
    load_manifest_file,
)
from rosalind_database_management.application.services.manifest_validation import (
    validate_manifest,
)
from rosalind_database_management.application.services.principal_binding import (
    PrincipalBindingError,
    PrincipalBindingService,
)
from rosalind_database_management.config import settings
from rosalind_database_management.domain.manifest import ManifestError

_PLANNED = (
    "status <environment>",
    "status --release <release>",
    "apply <environment> <release>",
    "resume <environment> <release>",
)


def _version() -> str:
    try:
        return version("rosalind-database-management")
    except PackageNotFoundError:
        return "0.0.0+unknown"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rosalind-migrate")
    parser.add_argument("--version", action="store_true")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("version", help="print the service version")

    validate = sub.add_parser(
        "validate-manifest", help="validate a release manifest and its revisions"
    )
    validate.add_argument("manifest", type=Path)
    validate.add_argument("--catalog-root", default=settings.catalog_root)

    plan = sub.add_parser("plan", help="print the dependency-ordered migration plan")
    plan.add_argument("manifest", type=Path)

    bind = sub.add_parser(
        "bind-principal",
        help="bind a validated Keycloak (issuer, subject) to an environment",
    )
    bind.add_argument("--environment", required=True, type=uuid.UUID)
    bind.add_argument("--issuer", required=True)
    bind.add_argument("--subject", required=True)

    return parser


def _validate_manifest(manifest_path: Path, catalog_root: str) -> int:
    manifest = load_manifest_file(manifest_path)
    catalog = DirectoryEnvironmentCatalog(Path(catalog_root))
    revisions = AlembicRevisionCatalog(catalog)
    validate_manifest(manifest, catalog, revisions)
    print(f"ok: release {manifest.release_id} ({len(manifest.components)} components)")
    return 0


def _plan(manifest_path: Path) -> int:
    manifest = load_manifest_file(manifest_path)
    print(f"release {manifest.release_id} (artifact {manifest.artifact})")
    for name in manifest.topological_order():
        component = manifest.components[name]
        target = component.target_revision
        print(f"  {name}: {component.migration_environment} -> {target}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.version or args.command == "version":
        print(_version())
        return 0

    if args.command == "validate-manifest":
        try:
            return _validate_manifest(args.manifest, args.catalog_root)
        except ManifestError as exc:
            print(f"invalid manifest: {exc}", file=sys.stderr)
            return 1

    if args.command == "plan":
        try:
            return _plan(args.manifest)
        except ManifestError as exc:
            print(f"invalid manifest: {exc}", file=sys.stderr)
            return 1

    if args.command == "bind-principal":
        return _bind_principal(args)

    if args.command is None:
        parser.print_help()
        return 0

    print(f"command not implemented yet: {args.command}", file=sys.stderr)
    print("planned commands:", file=sys.stderr)
    for planned in _PLANNED:
        print(f"  rosalind-migrate {planned}", file=sys.stderr)
    return 2


def _bind_principal(args: argparse.Namespace) -> int:
    service = PrincipalBindingService(
        ControlPrincipalRegistry(settings.control_database_url)
    )
    try:
        account_id = service.bind(
            environment_id=args.environment,
            issuer=args.issuer,
            subject=args.subject,
        )
    except PrincipalBindingError as exc:
        print(f"invalid binding: {exc}", file=sys.stderr)
        return 1
    print(f"bound {args.issuer}/{args.subject} to account {account_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
