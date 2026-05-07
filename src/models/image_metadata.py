"""Image metadata domain model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ImageMetadata:
    """Metadata persisted for an uploaded image.

    S3 stores the actual image bytes. DynamoDB stores this model so images can
    be listed, filtered, deleted, and downloaded later.
    """

    image_id: str
    owner_id: str
    object_key: str
    file_name: str
    content_type: str
    size_bytes: int
    created_at: str
    caption: str
    tags: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """Convert metadata to JSON-serializable response data."""
        return {
            "image_id": self.image_id,
            "owner_id": self.owner_id,
            "object_key": self.object_key,
            "file_name": self.file_name,
            "content_type": self.content_type,
            "size_bytes": self.size_bytes,
            "created_at": self.created_at,
            "caption": self.caption,
            "tags": list(self.tags),
        }
