"""Single-file configuration for the evaluation utility."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rag_eval.plan import RunPlan
from rag_eval.runtime import RuntimeSettings


@dataclass(frozen=True, slots=True)
class AccountSettings:
    name: str
    enron_user: str
    control_token_env: str
    jmap_token_env: str
    mcp_token_env: str
    diagnostic_database_url_env: str
    source_account_id: str


@dataclass(frozen=True, slots=True)
class EvaluationSettings:
    runtime: RuntimeSettings
    control_plane_base_url: str
    control_plane_timeout: float
    jmap_session_url: str
    jmap_mailbox: str
    mcp_url: str
    mcp_timeout: float
    messages_directory: Path
    accounts: dict[str, AccountSettings]
    plans: dict[str, RunPlan]


def load_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def required_env(name: str) -> str:
    value = os.environ.get(name)
    if value is None:
        raise ValueError(f"environment variable {name} is not set")
    return value


def load_settings(path: Path) -> EvaluationSettings:
    payload = load_toml(path)
    try:
        runtime_table = payload.get("runtime", {})
        runtime = RuntimeSettings(
            mode=str(runtime_table.get("mode", "managed")),
            repo_root=(
                Path(runtime_table["repo_root"])
                if runtime_table.get("repo_root")
                else None
            ),
            launch_recipe=str(runtime_table.get("launch_recipe", "up")),
            timeout_seconds=float(runtime_table.get("timeout_seconds", 600)),
            poll_seconds=float(runtime_table.get("poll_seconds", 2)),
            keycloak_issuer=(
                str(runtime_table["keycloak_issuer"])
                if runtime_table.get("keycloak_issuer")
                else None
            ),
        )
        control_plane = payload["control_plane"]
        jmap = payload["jmap"]
        mcp = payload["mcp"]
        messages = payload.get("messages", {})
        messages_path = Path(str(messages.get("directory", "messages")))
        if not messages_path.is_absolute():
            messages_path = (path.parent / messages_path).resolve()
        accounts: dict[str, AccountSettings] = {}
        for item in payload.get("accounts", []):
            account = AccountSettings(
                name=str(item["name"]),
                enron_user=str(item["enron_user"]),
                control_token_env=str(item["control_token_env"]),
                jmap_token_env=str(item["jmap_token_env"]),
                mcp_token_env=str(item["mcp_token_env"]),
                diagnostic_database_url_env=str(item["diagnostic_database_url_env"]),
                source_account_id=str(item["source_account_id"]),
            )
            if account.name in accounts:
                raise ValueError(f"duplicate account name {account.name!r}")
            if any(
                existing.enron_user == account.enron_user
                for existing in accounts.values()
            ):
                raise ValueError(f"duplicate EnronQA user {account.enron_user!r}")
            accounts[account.name] = account
        plans: dict[str, RunPlan] = {}
        for name, item in payload.get("plans", {}).items():
            account_name = str(item["account"])
            if account_name not in accounts:
                raise ValueError(
                    f"plan {name!r} references unknown account {account_name!r}"
                )
            plans[str(name)] = RunPlan(
                id=str(item["id"]),
                split=str(item["split"]),
                account=str(accounts[account_name].enron_user),
                query_ids=tuple(str(value) for value in item["query_ids"]),
                emails=int(item["emails"]),
                source=str(item.get("source", "reconstructed-enronqa")),
            )
        return EvaluationSettings(
            runtime=runtime,
            control_plane_base_url=str(control_plane["base_url"]),
            control_plane_timeout=float(control_plane.get("timeout_seconds", 30)),
            jmap_session_url=str(jmap["session_url"]),
            jmap_mailbox=str(jmap.get("mailbox", "INBOX")),
            mcp_url=str(mcp["url"]),
            mcp_timeout=float(mcp.get("timeout_seconds", 120)),
            messages_directory=messages_path,
            accounts=accounts,
            plans=plans,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid evaluation config {path}: {exc}") from exc


def account_for_user(settings: EvaluationSettings, enron_user: str) -> AccountSettings:
    for account in settings.accounts.values():
        if account.enron_user == enron_user:
            return account
    raise ValueError(f"no account configured for EnronQA user {enron_user!r}")
