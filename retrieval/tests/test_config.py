from rosalind_retrieval.config import Settings


def test_empty_dev_account_id_is_none() -> None:
    assert Settings.model_validate({"dev_account_id": ""}).dev_account_id is None
