"""Environment configuration."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Optional


class ConfigError(RuntimeError):
    """Raised when required environment configuration is invalid."""


@dataclass(frozen=True)
class Config:
    """Application configuration loaded from environment variables."""

    aws_region: str
    dynamodb_table_name: str
    image_bucket_name: str
    aws_endpoint_url: Optional[str]

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Config:
        """Load and validate required configuration."""
        aws_region = _require(env, "AWS_REGION")
        table_name = _require(env, "DYNAMODB_TABLE_NAME")
        bucket_name = _require(env, "IMAGE_BUCKET_NAME")
        endpoint_url = env.get("AWS_ENDPOINT_URL") or None

        return cls(
            aws_region=aws_region,
            dynamodb_table_name=table_name,
            image_bucket_name=bucket_name,
            aws_endpoint_url=endpoint_url,
        )


def _require(env: Mapping[str, str], key: str) -> str:
    value = env.get(key)
    if value is None or not value.strip():
        raise ConfigError(f"Missing required environment variable: {key}")
    return value

