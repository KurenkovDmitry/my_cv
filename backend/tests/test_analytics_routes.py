"""Контрактные тесты разделения публичной и административной аналитики."""

from app.bootstrap.create_app import create_app
from fastapi.testclient import TestClient


def test_analytics_routes_do_not_expose_admin_summary_publicly() -> None:
    """Оставляет ingest публичным, а summary регистрирует только под admin-prefix."""

    openapi_paths = create_app().openapi()["paths"]

    assert "get" in openapi_paths["/api/admin/analytics/summary"]
    assert "/api/public/analytics/summary" not in openapi_paths
    assert "post" in openapi_paths["/api/public/analytics/events/session"]
    assert "post" in openapi_paths["/api/public/analytics/events/section-view"]
    assert "post" in openapi_paths["/api/public/analytics/events/section-click"]
    assert "/api/admin/analytics/events/session" not in openapi_paths


def test_analytics_summary_requires_admin_session() -> None:
    """Не допускает анонимный запрос к зарегистрированной admin-сводке."""

    response = TestClient(create_app()).get("/api/admin/analytics/summary")

    assert response.status_code == 401
    assert response.json()["code"] == "ADMIN_AUTH_REQUIRED"


def test_public_analytics_summary_returns_not_found() -> None:
    """Не оставляет совместимый публичный alias для чувствительной сводки."""

    response = TestClient(create_app()).get("/api/public/analytics/summary")

    assert response.status_code == 404
