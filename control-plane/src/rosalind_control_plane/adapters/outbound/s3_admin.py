"""S3 bucket administration for per-user mail storage.

Only buckets are managed here. Per-user S3 *credentials* require an S3 identity
layer (for example SeaweedFS IAM or a scoped credential broker); the MVP stores
a per-environment credential reference that currently resolves to the shared
S3 identity. Swapping in per-user credentials does not change the registry or
the provisioning contract.
"""

from __future__ import annotations

from typing import Any

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError

__all__ = ["S3BucketAdmin"]

_MISSING_CODES = frozenset({"404", "NoSuchBucket", "NotFound"})


class S3BucketAdmin:
    def __init__(
        self,
        *,
        endpoint_url: str,
        access_key: str,
        secret_key: str,
        region: str = "us-east-1",
    ) -> None:
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            config=BotoConfig(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
            ),
        )

    def bucket_exists(self, name: str) -> bool:
        try:
            self._client.head_bucket(Bucket=name)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in _MISSING_CODES:
                return False
            raise
        return True

    def ensure_bucket(self, name: str) -> None:
        if not self.bucket_exists(name):
            self._client.create_bucket(Bucket=name)

    def delete_bucket(self, name: str) -> None:
        if not self.bucket_exists(name):
            return
        paginator = self._client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=name):
            contents = page.get("Contents", [])
            if contents:
                self._client.delete_objects(
                    Bucket=name,
                    Delete={"Objects": [{"Key": item["Key"]} for item in contents]},
                )
        self._client.delete_bucket(Bucket=name)
