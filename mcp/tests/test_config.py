from rosalind_mcp.config import Settings


def test_empty_dev_account_id_is_none() -> None:
    assert Settings.model_validate({"dev_account_id": ""}).dev_account_id is None


def test_default_audience_is_mcp_resource_url() -> None:
    assert Settings().keycloak_audience == "https://mcp.rosalind.test/"
