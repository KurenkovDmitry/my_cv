"""Контрактные тесты полного JSON Schema validator контента."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.modules.content.errors import ContentSchemaValidationError
from app.modules.content.infrastructure.json_schema_validator import (
    JsonSchemaContentValidator,
)


def _get_generated_preview_path() -> Path:
    """Возвращает versioned preview payload, которым пользуется fallback API."""

    return Path(__file__).resolve().parents[5] / "content" / "generated" / "portfolio.preview.json"


def test_schema_validator_accepts_generated_portfolio() -> None:
    """Защищает совместимость runtime payload и versioned schema."""

    portfolio_payload = json.loads(_get_generated_preview_path().read_text(encoding="utf-8"))
    assert isinstance(portfolio_payload, dict)

    JsonSchemaContentValidator().validate(portfolio_payload)


def test_schema_validator_returns_safe_field_coordinates() -> None:
    """Ошибка содержит JSON Pointer и правило, но не возвращает полный payload."""

    invalid_payload = json.loads(_get_generated_preview_path().read_text(encoding="utf-8"))
    assert isinstance(invalid_payload, dict)
    invalid_payload["profile"] = {}

    with pytest.raises(ContentSchemaValidationError) as captured_error:
        JsonSchemaContentValidator().validate(invalid_payload)

    assert captured_error.value.path == "/profile"
    assert captured_error.value.validation_rule == "required"
    assert "invalid_payload" not in str(captured_error.value)


def test_schema_validator_rejects_payload_without_runtime_required_sections() -> None:
    """Не допускает документ, который формально читается как JSON, но ломает public UI."""

    portfolio_payload = json.loads(_get_generated_preview_path().read_text(encoding="utf-8"))
    assert isinstance(portfolio_payload, dict)
    portfolio_payload.pop("legal")

    with pytest.raises(ContentSchemaValidationError) as captured_error:
        JsonSchemaContentValidator().validate(portfolio_payload)

    assert captured_error.value.path == ""
    assert captured_error.value.validation_rule == "required"
