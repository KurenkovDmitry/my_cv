"""Доменный порт проверки версионируемого формата контента."""

from __future__ import annotations

from typing import Protocol


class ContentSchemaValidator(Protocol):
    """Изолирует application-сценарии от конкретной JSON Schema-библиотеки."""

    def validate(self, payload: dict[str, object]) -> None:
        """Проверяет полный payload или поднимает стабильную component-ошибку."""
