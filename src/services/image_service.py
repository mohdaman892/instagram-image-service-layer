"""Image upload, listing, download, and deletion workflows.

This service is the business layer for the application. It validates upload
requests, decides the S3 object key, stores image bytes in S3, and persists
metadata in DynamoDB through repository protocols. The handler can pass either
JSON/base64 input or decoded multipart file input, and both paths meet here.
"""

from __future__ import annotations

import base64
import binascii
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4

from src.models.image_metadata import ImageMetadata
from src.repositories.metadata_repository import ImageFilters, MetadataRepository
from src.repositories.storage_repository import StorageRepository


class ImageValidationError(ValueError):
    """Raised when client-provided image input is missing or malformed."""


class ImageNotFoundError(LookupError):
    """Raised when metadata for a requested image id does not exist."""


@dataclass(frozen=True)
class UploadImageRequest:
    """Decoded upload request used by the service.

    Multipart requests already contain raw bytes, while JSON requests contain
    base64. The handler/service converts both forms into this single shape
    before writing to storage.
    """

    owner_id: str
    file_name: str
    content_type: str
    image_bytes: bytes
    caption: str
    tags: tuple[str, ...]


class ImageService:
    """Coordinates S3 object storage and DynamoDB metadata persistence."""

    def __init__(
        self,
        storage_repository: StorageRepository,
        metadata_repository: MetadataRepository,
    ) -> None:
        self._storage_repository = storage_repository
        self._metadata_repository = metadata_repository

    def upload(self, payload: dict[str, Any]) -> ImageMetadata:
        """Upload a JSON/base64 image request.

        This path is useful for scripts and automated tests. API clients such
        as Insomnia and Postman should usually use multipart upload, which the
        handler decodes before calling `upload_file`.
        """
        request = _parse_upload_request(payload)
        return self.upload_file(request)

    def upload_file(self, request: UploadImageRequest) -> ImageMetadata:
        """Upload an already-decoded image file and persist its metadata.

        S3 is written first because metadata points at the S3 object key. If
        the DynamoDB write fails after the S3 upload succeeds, the method tries
        to delete the S3 object so the two stores do not drift.
        """
        request = _validate_upload_request(request)
        image_id = str(uuid4())
        object_key = f"images/{request.owner_id}/{image_id}/{request.file_name}"
        metadata = ImageMetadata(
            image_id=image_id,
            owner_id=request.owner_id,
            object_key=object_key,
            file_name=request.file_name,
            content_type=request.content_type,
            size_bytes=len(request.image_bytes),
            created_at=datetime.now(timezone.utc).isoformat(),
            caption=request.caption,
            tags=request.tags,
        )

        self._storage_repository.put_bytes(
            object_key,
            request.image_bytes,
            request.content_type,
        )
        try:
            self._metadata_repository.put(metadata)
        except Exception:
            with suppress(Exception):
                self._storage_repository.delete(object_key)
            raise
        return metadata

    def list(self, filters: ImageFilters) -> list[ImageMetadata]:
        """List image metadata using optional query filters."""
        return self._metadata_repository.list(filters)

    def get_download(self, image_id: str) -> dict[str, Any]:
        """Return metadata plus a temporary S3 URL for clients that prefer links."""
        metadata = self._get_existing_metadata(image_id)
        return {
            "image": metadata.to_dict(),
            "download_url": self._storage_repository.create_download_url(metadata.object_key),
        }

    def download_file(self, image_id: str) -> tuple[ImageMetadata, bytes]:
        """Return metadata and raw bytes for direct API downloads."""
        metadata = self._get_existing_metadata(image_id)
        return metadata, self._storage_repository.get_bytes(metadata.object_key)

    def delete(self, image_id: str) -> None:
        """Delete image bytes from S3 and metadata from DynamoDB."""
        metadata = self._get_existing_metadata(image_id)
        self._storage_repository.delete(metadata.object_key)
        self._metadata_repository.delete(image_id)

    def _get_existing_metadata(self, image_id: str) -> ImageMetadata:
        if not image_id.strip():
            raise ImageValidationError("image_id must not be blank.")
        metadata = self._metadata_repository.get(image_id)
        if metadata is None:
            raise ImageNotFoundError(f"Image {image_id} was not found.")
        return metadata


def _parse_upload_request(payload: dict[str, Any]) -> UploadImageRequest:
    """Parse and validate a JSON/base64 upload payload."""
    owner_id = _required_string(payload, "owner_id")
    file_name = _required_string(payload, "file_name")
    content_type = _required_string(payload, "content_type")
    image_base64 = _required_string(payload, "image_base64")
    caption = _optional_string(payload, "caption") or ""
    tags = _parse_tags(payload.get("tags"))

    try:
        image_bytes = base64.b64decode(image_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageValidationError("image_base64 must contain valid base64 data.") from exc

    return _validate_upload_request(
        UploadImageRequest(
            owner_id=owner_id,
            file_name=file_name,
            content_type=content_type,
            image_bytes=image_bytes,
            caption=caption,
            tags=tags,
        )
    )


def _validate_upload_request(request: UploadImageRequest) -> UploadImageRequest:
    """Validate common upload rules and sanitize the file name."""
    if not request.content_type.startswith("image/"):
        raise ImageValidationError("content_type must be an image media type.")

    if not request.image_bytes:
        raise ImageValidationError("image file must not be empty.")

    safe_file_name = request.file_name.replace("\\", "/").split("/")[-1].strip()
    if not safe_file_name:
        raise ImageValidationError("file_name must include a usable file name.")

    return UploadImageRequest(
        owner_id=request.owner_id,
        file_name=safe_file_name,
        content_type=request.content_type,
        image_bytes=request.image_bytes,
        caption=request.caption,
        tags=request.tags,
    )


def _required_string(payload: dict[str, Any], key: str) -> str:
    """Read a required non-blank string from a JSON payload."""
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ImageValidationError(f"{key} is required.")
    return value.strip()


def _optional_string(payload: dict[str, Any], key: str) -> Optional[str]:
    """Read an optional string from a JSON payload."""
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ImageValidationError(f"{key} must be a string.")
    return value.strip()


def _parse_tags(value: Any) -> tuple[str, ...]:
    """Normalize a JSON tag array into unique non-blank tags."""
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ImageValidationError("tags must be an array of strings.")
    tags: list[str] = []
    for tag in value:
        if not isinstance(tag, str):
            raise ImageValidationError("tags must be an array of strings.")
        normalized = tag.strip()
        if normalized and normalized not in tags:
            tags.append(normalized)
    return tuple(tags)
