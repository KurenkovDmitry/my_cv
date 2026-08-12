"""Ошибки служебного import/export-контура."""

from __future__ import annotations

from typing import Final


# Общие коды скрывают потенциально чувствительный текст неизвестного ValueError.
INVALID_IMPORT_CANDIDATE_REQUEST_CODE: Final = "INVALID_IMPORT_CANDIDATE_REQUEST"
INVALID_IMPORT_CANDIDATE_APPLY_REQUEST_CODE: Final = "INVALID_IMPORT_CANDIDATE_APPLY_REQUEST"


class ResumeImportConversionError(ValueError):
    """Сигнализирует, что пользовательский resume-документ не удалось безопасно преобразовать."""

    code = "RESUME_IMPORT_CONVERSION_FAILED"

    def __init__(
        self,
        message: str = "Resume document could not be converted to portfolio.v1.",
    ) -> None:
        super().__init__(message)


class ImportCandidateUploadTooLargeError(ValueError):
    """Сигнализирует о превышении настраиваемого лимита upload."""

    code = "IMPORT_CANDIDATE_UPLOAD_TOO_LARGE"

    def __init__(self, maximum_size_bytes: int) -> None:
        super().__init__(
            f"Import candidate exceeds the maximum allowed size of {maximum_size_bytes} bytes.",
        )


class InvalidImportCandidateDocumentError(ValueError):
    """Сигнализирует о пустом, неподдерживаемом или подменённом документе."""

    code = "INVALID_IMPORT_CANDIDATE_DOCUMENT"

    def __init__(self, message: str = "Import candidate document is invalid.") -> None:
        super().__init__(message)


class ImportCandidateBaseVersionConflictError(ValueError):
    """Сигнализирует, что draft изменился после формирования field review."""

    code = "IMPORT_CANDIDATE_BASE_VERSION_CONFLICT"

    def __init__(self) -> None:
        super().__init__(
            "Draft version changed after import review; generate the review again.",
        )


class ImportCandidateBaseVersionMissingError(ImportCandidateBaseVersionConflictError):
    """Сигнализирует, что legacy candidate не содержит доверенную базовую версию."""

    code = "IMPORT_CANDIDATE_BASE_VERSION_MISSING"

    def __init__(self) -> None:
        ValueError.__init__(
            self,
            "Import candidate has no trusted base version; create a new candidate before applying it.",
        )


class ImportCandidateIntegrityError(ValueError):
    """Сигнализирует о несовпадении staged-файла и checksum из registry."""

    code = "IMPORT_CANDIDATE_INTEGRITY_CHECK_FAILED"

    def __init__(self) -> None:
        super().__init__(
            "Import candidate integrity check failed; upload the source document again.",
        )
