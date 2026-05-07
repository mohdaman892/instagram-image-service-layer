"""API Gateway response helpers."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any


def json_response(status_code: int, body: Mapping[str, Any]) -> dict[str, Any]:
    """Build a JSON API Gateway proxy response."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
        },
        "body": json.dumps(body, separators=(",", ":")),
    }


def error_response(status_code: int, code: str, message: str) -> dict[str, Any]:
    """Build a consistent JSON error response."""
    return json_response(
        status_code,
        {
            "error": {
                "code": code,
                "message": message,
            }
        },
    )
