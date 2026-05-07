"""Unit tests for image service workflows."""

from __future__ import annotations

import base64
from unittest.mock import Mock

import pytest

from src.models.image_metadata import ImageMetadata
from src.repositories.metadata_repository import ImageFilters
from src.services.image_service import ImageNotFoundError, ImageService, ImageValidationError


def test_upload_stores_image_and_metadata() -> None:
    storage = Mock()
    metadata_repository = Mock()
    service = ImageService(storage, metadata_repository)

    metadata = service.upload(
        {
            "owner_id": "user-1",
            "file_name": "../photo.png",
            "content_type": "image/png",
            "caption": "A photo",
            "tags": ["travel", "travel", "summer"],
            "image_base64": base64.b64encode(b"image bytes").decode("ascii"),
        }
    )

    assert metadata.owner_id == "user-1"
    assert metadata.file_name == "photo.png"
    assert metadata.content_type == "image/png"
    assert metadata.size_bytes == len(b"image bytes")
    assert metadata.tags == ("travel", "summer")
    storage.put_bytes.assert_called_once_with(metadata.object_key, b"image bytes", "image/png")
    metadata_repository.put.assert_called_once_with(metadata)


def test_upload_rejects_missing_required_field() -> None:
    service = ImageService(Mock(), Mock())

    with pytest.raises(ImageValidationError, match="owner_id is required"):
        service.upload({})


def test_upload_deletes_s3_object_when_metadata_persistence_fails() -> None:
    storage = Mock()
    metadata_repository = Mock()
    metadata_repository.put.side_effect = RuntimeError("dynamodb failed")
    service = ImageService(storage, metadata_repository)

    with pytest.raises(RuntimeError, match="dynamodb failed"):
        service.upload(
            {
                "owner_id": "user-1",
                "file_name": "photo.png",
                "content_type": "image/png",
                "image_base64": base64.b64encode(b"image bytes").decode("ascii"),
            }
        )

    object_key = metadata_repository.put.call_args.args[0].object_key
    storage.delete.assert_called_once_with(object_key)


def test_upload_rejects_non_image_content_type() -> None:
    service = ImageService(Mock(), Mock())

    with pytest.raises(ImageValidationError, match="content_type must be an image"):
        service.upload(
            {
                "owner_id": "user-1",
                "file_name": "note.txt",
                "content_type": "text/plain",
                "image_base64": base64.b64encode(b"hello").decode("ascii"),
            }
        )


def test_upload_rejects_invalid_base64() -> None:
    service = ImageService(Mock(), Mock())

    with pytest.raises(ImageValidationError, match="valid base64"):
        service.upload(
            {
                "owner_id": "user-1",
                "file_name": "photo.png",
                "content_type": "image/png",
                "image_base64": "not base64",
            }
        )


def test_list_delegates_to_metadata_repository() -> None:
    metadata_repository = Mock()
    metadata_repository.list.return_value = [_metadata()]
    service = ImageService(Mock(), metadata_repository)
    filters = ImageFilters(owner_id="user-1", tag="summer")

    result = service.list(filters)

    assert result == [_metadata()]
    metadata_repository.list.assert_called_once_with(filters)


def test_get_download_returns_metadata_and_presigned_url() -> None:
    storage = Mock()
    storage.create_download_url.return_value = "http://download"
    metadata_repository = Mock()
    metadata_repository.get.return_value = _metadata()
    service = ImageService(storage, metadata_repository)

    result = service.get_download("img-1")

    assert result["image"]["image_id"] == "img-1"
    assert result["download_url"] == "http://download"
    storage.create_download_url.assert_called_once_with("images/user-1/img-1/photo.png")


def test_download_file_returns_metadata_and_bytes() -> None:
    storage = Mock()
    storage.get_bytes.return_value = b"image-bytes"
    metadata_repository = Mock()
    metadata_repository.get.return_value = _metadata()
    service = ImageService(storage, metadata_repository)

    metadata, body = service.download_file("img-1")

    assert metadata == _metadata()
    assert body == b"image-bytes"
    storage.get_bytes.assert_called_once_with("images/user-1/img-1/photo.png")


def test_get_download_raises_for_missing_image() -> None:
    metadata_repository = Mock()
    metadata_repository.get.return_value = None
    service = ImageService(Mock(), metadata_repository)

    with pytest.raises(ImageNotFoundError):
        service.get_download("missing")


def test_delete_removes_s3_object_then_metadata() -> None:
    storage = Mock()
    metadata_repository = Mock()
    metadata_repository.get.return_value = _metadata()
    service = ImageService(storage, metadata_repository)

    service.delete("img-1")

    storage.delete.assert_called_once_with("images/user-1/img-1/photo.png")
    metadata_repository.delete.assert_called_once_with("img-1")


def _metadata() -> ImageMetadata:
    return ImageMetadata(
        image_id="img-1",
        owner_id="user-1",
        object_key="images/user-1/img-1/photo.png",
        file_name="photo.png",
        content_type="image/png",
        size_bytes=10,
        created_at="2026-05-07T00:00:00+00:00",
        caption="A photo",
        tags=("summer",),
    )
