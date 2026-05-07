"""Dependency construction.

The Lambda handler asks this module for service objects instead of creating AWS
clients by itself. That is a small dependency-injection pattern: handlers stay
focused on HTTP routing, services stay focused on business behavior, and
repositories own AWS SDK calls.
"""

from __future__ import annotations

import boto3
from botocore.config import Config as BotoConfig

from src.repositories.metadata_repository import DynamoDbMetadataRepository
from src.repositories.storage_repository import S3StorageRepository
from src.services.health_service import HealthService
from src.services.image_service import ImageService
from src.utils.config import Config


def _boto_config() -> BotoConfig:
    """Return conservative boto3 timeouts for local Lambda execution."""
    return BotoConfig(
        connect_timeout=2,
        read_timeout=2,
        retries={"max_attempts": 2, "mode": "standard"},
    )


def build_health_service(config: Config) -> HealthService:
    """Build the health service.

    The `config` argument keeps the factory signature consistent with the other
    service builders. Health currently does not need AWS clients.
    """
    _ = config
    return HealthService()


def build_image_service(config: Config) -> ImageService:
    """Build the image service with S3 and DynamoDB repositories."""
    boto_config = _boto_config()
    dynamodb_client = boto3.client(
        "dynamodb",
        region_name=config.aws_region,
        endpoint_url=config.aws_endpoint_url,
        config=boto_config,
    )
    s3_client = boto3.client(
        "s3",
        region_name=config.aws_region,
        endpoint_url=config.aws_endpoint_url,
        config=boto_config,
    )
    metadata_repository = DynamoDbMetadataRepository(dynamodb_client, config.dynamodb_table_name)
    storage_repository = S3StorageRepository(s3_client, config.image_bucket_name)
    return ImageService(storage_repository, metadata_repository)
