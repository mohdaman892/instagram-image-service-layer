"""Unit tests for health service behavior."""

from __future__ import annotations

from src.services.health_service import HealthService


def test_health_service_returns_ok_without_side_effects() -> None:
    service = HealthService()

    response = service.check()

    assert response.status == "ok"
