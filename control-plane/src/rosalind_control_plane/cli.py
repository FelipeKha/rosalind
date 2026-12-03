"""``rosalind-control`` command entry point.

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

from sqlalchemy.engine import make_url

from rosalind_control_plane.adapters.outbound.alembic_runner import (
    AlembicRevisionCatalog,
)
from rosalind_control_plane.adapters.outbound.control_principals import (
    ControlPrincipalRegistry,
)
from rosalind_control_plane.adapters.outbound.environment_catalog import (
    DirectoryEnvironmentCatalog,
)
from rosalind_control_plane.adapters.outbound.postgres_admin import (
    PostgresDatabaseAdmin,
)
from rosalind_control_plane.application.manifest_loader import (
    load_manifest_file,
)
from rosalind_control_plane.application.ports.stalwart import StalwartIdentity
from rosalind_control_plane.application.services.account_lifecycle import (
    AccountLifecycleError,
    AccountLifecycleService,
)
from rosalind_control_plane.application.services.mail_provisioning import (
    MailProvisioningError,
    MailProvisioningRequest,
    MailProvisioningService,
)
from rosalind_control_plane.application.services.manifest_validation import (
    validate_manifest,
)
from rosalind_control_plane.application.services.principal_binding import (
    PrincipalBindingError,
    PrincipalBindingService,
)
from rosalind_control_plane.composition import build_mail_provisioning_service
from rosalind_control_plane.config import settings
from rosalind_control_plane.domain.manifest import ManifestError

_PLANNED = (
    "status <environment>",
    "status --release <release>",
    "apply <environment> <release>",
    "resume <environment> <release>",
)


def _version() -> str:
    try:
        return version("rosalind-control-plane")
    except PackageNotFoundError:
        return "0.0.0+unknown"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rosalind-control")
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

    suspend = sub.add_parser(
        "suspend-account", help="suspend a Rosalind account by internal id"
    )
    suspend.add_argument("--account", required=True, type=uuid.UUID)

    activate = sub.add_parser(
        "activate-account", help="reactivate a suspended Rosalind account"
    )
    activate.add_argument("--account", required=True, type=uuid.UUID)

    sub.add_parser(
        "bootstrap-database", help="create the control-plane database if missing"
    )

    ensure_account = sub.add_parser(
        "ensure-account", help="resolve or create an account for (issuer, subject)"
    )
    ensure_account.add_argument("--issuer", required=True)
    ensure_account.add_argument("--subject", required=True)

    provision = sub.add_parser(
        "provision-mail", help="provision a user's isolated Stalwart environment"
    )
    provision.add_argument("--account", required=True, type=uuid.UUID)
    provision.add_argument("--operation", required=True)
    provision.add_argument("--domain", required=True)
    provision.add_argument("--username", required=True)
    provision.add_argument("--issuer", required=True)
    provision.add_argument("--audience", default="stalwart-mail")
    provision.add_argument("--claim-username", default="sub")

    suspend_mail = sub.add_parser(
        "suspend-mail", help="stop a mail environment and make it unroutable"
    )
    suspend_mail.add_argument("--environment", required=True, type=uuid.UUID)

    resume_mail = sub.add_parser(
        "resume-mail", help="restart a suspended mail environment"
    )
    resume_mail.add_argument("--environment", required=True, type=uuid.UUID)

    delete_mail = sub.add_parser(
        "delete-mail", help="delete a mail environment (data retained by default)"
    )
    delete_mail.add_argument("--environment", required=True, type=uuid.UUID)
    delete_mail.add_argument("--purge", action="store_true")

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

    if args.command == "suspend-account":
        return _set_account_status(args.account, "suspended")

    if args.command == "activate-account":
        return _set_account_status(args.account, "active")

    if args.command == "bootstrap-database":
        return _bootstrap_database()

    if args.command == "ensure-account":
        return _ensure_account(args.issuer, args.subject)

    if args.command == "provision-mail":
        return _provision_mail(args)

    if args.command == "suspend-mail":
        return _mail_lifecycle(args.environment, "suspend")

    if args.command == "resume-mail":
        return _mail_lifecycle(args.environment, "resume")

    if args.command == "delete-mail":
        return _mail_lifecycle(args.environment, "delete", purge=args.purge)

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


def _set_account_status(account_id: uuid.UUID, status: str) -> int:
    service = AccountLifecycleService(
        ControlPrincipalRegistry(settings.control_database_url)
    )
    try:
        new_status = service.set_status(account_id, status)
    except AccountLifecycleError as exc:
        print(f"invalid account transition: {exc}", file=sys.stderr)
        return 1
    print(f"account {account_id} is now {new_status}")
    return 0


def _bootstrap_database() -> int:
    database = make_url(settings.control_database_url).database
    if not database:
        print("control database URL has no database name", file=sys.stderr)
        return 1
    admin = PostgresDatabaseAdmin(settings.database_admin_url)
    if admin.database_exists(database):
        print(f"control database {database} already exists")
        return 0
    admin.create_database(database)
    print(f"created control database {database}")
    return 0


def _ensure_account(issuer: str, subject: str) -> int:
    issuer = issuer.strip()
    subject = subject.strip()
    if not issuer or not subject:
        print("issuer and subject must not be empty", file=sys.stderr)
        return 1
    account_id = ControlPrincipalRegistry(
        settings.control_database_url
    ).resolve_or_create(issuer, subject)
    print(account_id)
    return 0


def _provision_mail(args: argparse.Namespace) -> int:
    service: MailProvisioningService = build_mail_provisioning_service()
    try:
        environment = service.provision(
            MailProvisioningRequest(
                account_id=args.account,
                operation_id=args.operation,
                identity=StalwartIdentity(
                    domain=args.domain,
                    username=args.username,
                    issuer_url=args.issuer,
                    audience=args.audience,
                    claim_username=args.claim_username,
                ),
            )
        )
    except MailProvisioningError as exc:
        print(f"mail provisioning failed: {exc}", file=sys.stderr)
        return 1
    print(
        f"mail environment {environment.environment_id} is {environment.status.value} "
        f"at {environment.private_endpoint}"
    )
    return 0


def _mail_lifecycle(
    environment_id: uuid.UUID, action: str, *, purge: bool = False
) -> int:
    service: MailProvisioningService = build_mail_provisioning_service()
    try:
        if action == "suspend":
            environment = service.suspend(environment_id)
        elif action == "resume":
            environment = service.resume(environment_id)
        else:
            environment = service.delete(environment_id, purge_data=purge)
    except MailProvisioningError as exc:
        print(f"mail environment {action} failed: {exc}", file=sys.stderr)
        return 1
    print(
        f"mail environment {environment.environment_id} is {environment.status.value}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
