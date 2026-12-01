"""``rosalind-migrate`` command entry point.

Only ``version`` is implemented in the scaffold. Manifest validation, planning,
status, apply and resume arrive with the release-manifest milestone; they will
call the same application services as the control plane, never a second
migration path.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version

_PLANNED = (
    "validate-manifest <release>",
    "plan <environment> <release>",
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rosalind-migrate")
    parser.add_argument("command", nargs="?")
    parser.add_argument("rest", nargs="*")
    parser.add_argument("--version", action="store_true")
    args = parser.parse_args(argv)

    if args.version or args.command == "version":
        print(_version())
        return 0

    if args.command is None:
        parser.print_help()
        return 0

    print(f"command not implemented yet: {args.command}", file=sys.stderr)
    print("planned commands:", file=sys.stderr)
    for planned in _PLANNED:
        print(f"  rosalind-migrate {planned}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
