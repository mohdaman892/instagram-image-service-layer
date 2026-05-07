"""DynamoDB repository for image metadata.

The service stores image bytes in S3 and keeps searchable information in
DynamoDB. This repository is the only place that knows how `ImageMetadata`
maps to DynamoDB attribute values, which keeps boto3 details out of services
and handlers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional, Protocol

from botocore.client import BaseClient

from src.models.image_metadata import ImageMetadata


class MetadataRepository(Protocol):
    """Persistence boundary used by the service layer.

    Tests can provide a mock or in-memory implementation of this protocol,
    while production/local development uses `DynamoDbMetadataRepository`.
    """

    def put(self, metadata: ImageMetadata) -> None:
        """Store image metadata."""

    def get(self, image_id: str) -> Optional[ImageMetadata]:
        """Fetch metadata by image id."""

    def list(self, filters: ImageFilters) -> list[ImageMetadata]:
        """List metadata using optional filters."""

    def delete(self, image_id: str) -> None:
        """Delete metadata by image id."""


@dataclass(frozen=True)
class ImageFilters:
    """Optional filters accepted by `GET /images`.

    `owner_id` and `content_type` can use DynamoDB indexes created by the local
    deploy script. `tag` is applied in application code because DynamoDB does
    not index arbitrary values inside the stored tag list in this simple design.
    """

    owner_id: Optional[str] = None
    content_type: Optional[str] = None
    tag: Optional[str] = None


class DynamoDbMetadataRepository:
    """Stores and reads image metadata from DynamoDB."""

    def __init__(self, dynamodb_client: BaseClient, table_name: str) -> None:
        self._client = dynamodb_client
        self._table_name = table_name

    def put(self, metadata: ImageMetadata) -> None:
        """Store image metadata as a DynamoDB item."""
        self._client.put_item(
            TableName=self._table_name,
            Item=_to_item(metadata),
        )

    def get(self, image_id: str) -> Optional[ImageMetadata]:
        """Fetch image metadata by id."""
        response = self._client.get_item(
            TableName=self._table_name,
            Key={"image_id": {"S": image_id}},
        )
        item = response.get("Item")
        if not item:
            return None
        return _from_item(item)

    def list(self, filters: ImageFilters) -> list[ImageMetadata]:
        """List images, preferring indexed queries for common filters.

        Querying by `owner_id` or `content_type` is efficient because the table
        has global secondary indexes for those fields. Listing without either
        filter uses a scan, which is acceptable for this local assignment but
        should be paginated for a real high-volume service.
        """
        if filters.owner_id:
            response = self._client.query(
                TableName=self._table_name,
                IndexName="owner_id-created_at-index",
                KeyConditionExpression="owner_id = :owner_id",
                ExpressionAttributeValues={":owner_id": {"S": filters.owner_id}},
                ScanIndexForward=False,
            )
        elif filters.content_type:
            response = self._client.query(
                TableName=self._table_name,
                IndexName="content_type-created_at-index",
                KeyConditionExpression="content_type = :content_type",
                ExpressionAttributeValues={":content_type": {"S": filters.content_type}},
                ScanIndexForward=False,
            )
        else:
            response = self._client.scan(TableName=self._table_name)

        images = [_from_item(item) for item in response.get("Items", [])]
        return [
            image
            for image in images
            if _matches_filter(image, filters)
        ]

    def delete(self, image_id: str) -> None:
        """Delete image metadata."""
        self._client.delete_item(
            TableName=self._table_name,
            Key={"image_id": {"S": image_id}},
        )


def _matches_filter(metadata: ImageMetadata, filters: ImageFilters) -> bool:
    if filters.owner_id and metadata.owner_id != filters.owner_id:
        return False
    if filters.content_type and metadata.content_type != filters.content_type:
        return False
    return not (filters.tag and filters.tag not in metadata.tags)


def _to_item(metadata: ImageMetadata) -> dict[str, dict[str, Any]]:
    """Convert the domain model into DynamoDB's low-level attribute format."""
    item: dict[str, dict[str, Any]] = {
        "image_id": {"S": metadata.image_id},
        "owner_id": {"S": metadata.owner_id},
        "object_key": {"S": metadata.object_key},
        "file_name": {"S": metadata.file_name},
        "content_type": {"S": metadata.content_type},
        "size_bytes": {"N": str(metadata.size_bytes)},
        "created_at": {"S": metadata.created_at},
        "caption": {"S": metadata.caption},
    }
    if metadata.tags:
        item["tags"] = {"L": [{"S": tag} for tag in metadata.tags]}
    return item


def _from_item(item: dict[str, dict[str, Any]]) -> ImageMetadata:
    """Convert a DynamoDB item back into the domain model."""
    tags_attribute = item.get("tags", {}).get("L", [])
    tags = tuple(tag.get("S", "") for tag in tags_attribute if tag.get("S"))
    return ImageMetadata(
        image_id=item["image_id"]["S"],
        owner_id=item["owner_id"]["S"],
        object_key=item["object_key"]["S"],
        file_name=item.get("file_name", {"S": ""})["S"],
        content_type=item["content_type"]["S"],
        size_bytes=int(item["size_bytes"]["N"]),
        created_at=item["created_at"]["S"],
        caption=item.get("caption", {"S": ""})["S"],
        tags=tags,
    )
