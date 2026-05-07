"""Health-check business workflow.

This module intentionally keeps the health check small and side-effect free.
The endpoint is used by humans, deployment scripts, and API clients to confirm
that the Lambda handler is reachable. It should not write sample image rows or
touch S3/DynamoDB because that makes simple health checks change application
data.
"""

from __future__ import annotations

from src.models.responses import HealthResponse
from src.utils.logging import get_logger

logger = get_logger(__name__)


class HealthService:
    """Returns a lightweight status response for the health endpoint."""

    def check(self) -> HealthResponse:
        """Return `ok` when request routing reached the service layer."""
        logger.info("health_check_ok")
        return HealthResponse(status="ok")
