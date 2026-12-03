from __future__ import annotations

from sqlalchemy import Table

from rosalind_control_plane.adapters.outbound.persistence import MailEnvironment


def test_mail_environment_lives_in_control_schema() -> None:
    assert MailEnvironment.__table__.schema == "control"
    assert MailEnvironment.__tablename__ == "mail_environments"


def test_mail_environment_has_live_account_unique_index() -> None:
    table = MailEnvironment.__table__
    assert isinstance(table, Table)
    names = {index.name for index in table.indexes}
    assert "uq_mail_environments_account_live" in names


def test_mail_environment_stores_secret_references_only() -> None:
    columns = set(MailEnvironment.__table__.columns.keys())
    assert "database_secret_ref" in columns
    assert "s3_secret_ref" in columns
    assert "password" not in columns
    assert "database_url" not in columns
    assert "s3_secret_key" not in columns
