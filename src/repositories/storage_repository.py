"""S3 repository for image object storage.

Image bytes are intentionally kept out of DynamoDB. This repository owns the
S3 operations needed by the service layer: upload, direct download, delete, and
presigned URL creation.
"""

from __future__ import annotations

from typing import Protocol

from botocore.client import BaseClient


class StorageRepository(Protocol):
    """Object storage boundary used by `ImageService`."""

    def put_bytes(self, key: str, body: bytes, content_type: str) -> None:
        """Store bytes at an object key."""

    def get_bytes(self, key: str) -> bytes:
        """Read bytes from an object key."""

    def delete(self, key: str) -> None:
        """Delete bytes at an object key."""

    def create_download_url(self, key: str, expires_in: int = 3600) -> str:
        """Create a short-lived download URL for an object."""


class S3StorageRepository:
    """Stores image bytes in one S3 bucket."""

    def __init__(self, s3_client: BaseClient, bucket_name: str) -> None:
        self._client = s3_client
        self._bucket_name = bucket_name

    def put_bytes(self, key: str, body: bytes, content_type: str) -> None:
        """Upload bytes to S3."""
        if not key.strip():
            raise ValueError("S3 object key must not be blank.")
        self._client.put_object(
            Bucket=self._bucket_name,
            Key=key,
            Body=body,
            ContentType=content_type,
        )

    def get_bytes(self, key: str) -> bytes:
        """Read bytes from S3."""
        if not key.strip():
            raise ValueError("S3 object key must not be blank.")
        response = self._client.get_object(Bucket=self._bucket_name, Key=key)
        return bytes(response["Body"].read())

    def delete(self, key: str) -> None:
        """Delete bytes from S3."""
        if not key.strip():
            raise ValueError("S3 object key must not be blank.")
        self._client.delete_object(Bucket=self._bucket_name, Key=key)

    def create_download_url(self, key: str, expires_in: int = 3600) -> str:
        """Create a presigned S3 GET URL."""
        if not key.strip():
            raise ValueError("S3 object key must not be blank.")
        return str(
            self._client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._bucket_name, "Key": key},
                ExpiresIn=expires_in,
            )
        )
