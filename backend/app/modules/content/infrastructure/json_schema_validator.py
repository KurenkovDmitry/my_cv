"""JSON Schema-адаптер проверки полного snapshot payload."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from app.modules.content.domain.schema_validation import ContentSchemaValidator
from app.modules.content.errors import ContentSchemaValidationError
from app.repository_resources import resolve_repository_resource


def _get_portfolio_schema_path() -> Path:
    """Возвращает путь к versioned schema из корня монорепозитория."""

    return resolve_repository_resource("schemas/portfolio.v1.schema.json")


class JsonSchemaContentValidator(ContentSchemaValidator):
    """Проверяет portfolio.v1 через Draft 2020-12 без сетевых обращений.

    Schema загружается один раз при создании singleton-зависимости. Ошибка
    пользовательского payload преобразуется в стабильную component-ошибку;
    исходный контент и внутренний traceback наружу не передаются.
    """

    def __init__(self, schema_path: Path | None = None) -> None:
        resolved_schema_path = schema_path or _get_portfolio_schema_path()
        schema_document = json.loads(resolved_schema_path.read_text(encoding="utf-8"))
        if not isinstance(schema_document, dict):
            raise TypeError("Portfolio content schema must be a JSON object.")
        Draft202012Validator.check_schema(schema_document)
        self._validator = Draft202012Validator(schema_document)

    def validate(self, payload: dict[str, object]) -> None:
        """Возвращает первую детерминированную ошибку полного schema validation."""

        validation_errors = sorted(
            self._validator.iter_errors(payload),
            key=lambda error: tuple(str(path_part) for path_part in error.absolute_path),
        )
        if not validation_errors:
            return

        validation_error = validation_errors[0]
        json_pointer = "/" + "/".join(
            _escape_json_pointer_segment(str(path_part))
            for path_part in validation_error.absolute_path
        )
        raise ContentSchemaValidationError(
            path=json_pointer if json_pointer != "/" else "",
            validation_rule=str(validation_error.validator),
            message=validation_error.message,
        )


def _escape_json_pointer_segment(segment: str) -> str:
    """Экранирует один сегмент RFC 6901 для безопасного указания поля."""

    return segment.replace("~", "~0").replace("/", "~1")
