"""S3-compatible artifact store. Objects are always tenant-scoped."""
from __future__ import annotations

from pathlib import Path
from typing import BinaryIO

import boto3
from botocore.config import Config

from .config import Settings


class ArtifactStore:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.object_store_endpoint,
            region_name=settings.object_store_region,
            aws_access_key_id=settings.object_store_access_key.get_secret_value(),
            aws_secret_access_key=settings.object_store_secret_key.get_secret_value(),
            use_ssl=settings.object_store_secure,
            config=Config(
                signature_version="s3v4",
                retries={"max_attempts": 5, "mode": "standard"},
                connect_timeout=5,
                read_timeout=30,
            ),
        )

    def put_file(self, key: str, fileobj: BinaryIO, size: int, sha256: str) -> None:
        if not key or key.startswith("/") or ".." in Path(key).parts:
            raise ValueError("artifact key is invalid")
        extra_args = {
            "ContentType": "application/gzip",
            "Metadata": {"sha256": sha256, "size": str(size)},
        }
        if self.settings.object_store_server_side_encryption:
            extra_args["ServerSideEncryption"] = self.settings.object_store_server_side_encryption
        self.client.upload_fileobj(fileobj, self.settings.object_store_bucket, key, ExtraArgs=extra_args)

    def download_file(self, key: str, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        self.client.download_file(self.settings.object_store_bucket, key, str(target))

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.settings.object_store_bucket, Key=key)

    def check(self) -> None:
        self.client.head_bucket(Bucket=self.settings.object_store_bucket)
