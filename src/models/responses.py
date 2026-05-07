"""Response domain models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HealthResponse:
    """Small response returned by `GET /health`."""

    status: str

    def to_dict(self) -> dict[str, str]:
        """Convert the response to an API-safe dictionary."""
        return {"status": self.status}
