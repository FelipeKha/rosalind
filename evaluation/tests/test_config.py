from __future__ import annotations

from pathlib import Path

import pytest

from rag_eval.config import account_for_user, load_settings


def test_one_config_contains_shared_accounts_and_named_plans(
    tmp_path: Path,
) -> None:
    config = tmp_path / "evaluate.toml"
    config.write_text(
        """
[runtime]
mode = "local"
launch_recipe = "up"

[control_plane]
base_url = "https://api.test"

[jmap]
session_url = "https://jmap.test/.well-known/jmap"
mailbox = "INBOX"

[mcp]
url = "https://mcp.test/mcp"

[[accounts]]
name = "alice-eval"
enron_user = "alice"
control_token_env = "ALICE_CONTROL"
jmap_token_env = "ALICE_JMAP"
mcp_token_env = "ALICE_MCP"
diagnostic_database_url_env = "ALICE_DB"
source_account_id = "00000000-0000-0000-0000-000000000001"

[plans.smoke]
id = "smoke-alice-1"
split = "dev"
account = "alice-eval"
query_ids = ["q1"]
emails = 1
""",
        encoding="utf-8",
    )
    settings = load_settings(config)
    assert settings.runtime.mode == "local"
    assert settings.jmap_mailbox == "INBOX"
    account = settings.accounts["alice-eval"]
    assert account.diagnostic_database_url_env == "ALICE_DB"
    assert account_for_user(settings, "alice") is account
    assert settings.plans["smoke"].id == "smoke-alice-1"
    assert settings.plans["smoke"].account == "alice"


def test_plan_cannot_reference_unknown_account(tmp_path: Path) -> None:
    config = tmp_path / "evaluate.toml"
    config.write_text(
        """
[control_plane]
base_url = "https://api.test"
[jmap]
session_url = "https://jmap.test"
[mcp]
url = "https://mcp.test/mcp"
[plans.smoke]
id = "smoke"
split = "dev"
account = "missing"
query_ids = ["q1"]
emails = 1
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unknown account"):
        load_settings(config)
