"""Стабильные ошибки сценариев истории контента и rollback."""

from __future__ import annotations


class ContentSnapshotRollbackConflictError(RuntimeError):
    """Сигнализирует, что draft изменился после подтверждения rollback.

    Ошибка защищает более свежие изменения администратора от неявной
    перезаписи. Клиент должен заново загрузить актуальный draft и повторить
    осознанное подтверждение операции.
    """

    code = "CONTENT_SNAPSHOT_ROLLBACK_CONFLICT"

    def __init__(self, *, expected_checksum: str, actual_checksum: str) -> None:
        super().__init__("Draft snapshot was changed before rollback confirmation.")
        self.expected_checksum = expected_checksum
        self.actual_checksum = actual_checksum


class ContentAssetReferencedByRevisionError(ValueError):
    """Сигнализирует, что удаление файла разрушит исторический rollback."""

    code = "CONTENT_ASSET_REFERENCED_BY_REVISION"

    def __init__(self, asset_id: str) -> None:
        super().__init__(
            f"Content asset '{asset_id}' is referenced by snapshot version history.",
        )
        self.asset_id = asset_id


class ContentSchemaValidationError(ValueError):
    """Сигнализирует, что snapshot не соответствует версионируемой JSON Schema."""

    code = "CONTENT_SCHEMA_VALIDATION_FAILED"

    def __init__(self, *, path: str, validation_rule: str, message: str) -> None:
        super().__init__("Portfolio snapshot does not match its content schema.")
        self.path = path
        self.validation_rule = validation_rule
        self.validation_message = message
