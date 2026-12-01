#!/usr/bin/env python3
"""Render the Stalwart provisioning templates from the local environment."""

from __future__ import annotations

import os
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"

DEFAULTS = {
    "ALICE_DOMAIN": "alice.rosalind.test",
    "ALICE_USER": "alice",
    "ALICE_PASSWORD": "alice-dev-password",
    "BOB_DOMAIN": "bob.rosalind.test",
    "BOB_USER": "bob",
    "BOB_PASSWORD": "bob-dev-password",
    "MAIL_S3_BUCKET_ALICE": "stalwart-alice",
    "MAIL_S3_BUCKET_BOB": "stalwart-bob",
    "STALWART_RECOVERY_PASSWORD": "admin-dev-password",
}


def load_env() -> dict[str, str]:
    env = dict(os.environ)
    if ENV_FILE.exists():
        for raw_line in ENV_FILE.read_text().splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env.setdefault(key.strip(), value.strip().strip("\"'"))
    for key, value in DEFAULTS.items():
        env.setdefault(key, value)
    return env


def main() -> None:
    env = load_env()
    output_dir = ROOT / "provisioning" / "rendered"
    output_dir.mkdir(parents=True, exist_ok=True)

    for profile in ("alice", "bob"):
        template_path = ROOT / "provisioning" / f"{profile}.ndjson.tmpl"
        template = Template(template_path.read_text())
        rendered = template.substitute(env)
        (output_dir / f"{profile}.ndjson").write_text(rendered)

    print(f"Rendered provisioning plans in {output_dir}")


if __name__ == "__main__":
    main()
