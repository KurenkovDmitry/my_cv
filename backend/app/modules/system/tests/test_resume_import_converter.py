"""Тесты безопасного адаптера запуска CV importer."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from app.config.settings import Settings
from app.modules.system.application.resume_import_converter import ResumeImportConverter
from app.modules.system.errors import (
    ImportCandidateUploadTooLargeError,
    InvalidImportCandidateDocumentError,
    ResumeImportConversionError,
)


def _build_converter() -> ResumeImportConverter:
    """Создаёт converter с изолированной конфигурацией внешнего Python-модуля."""

    return ResumeImportConverter(
        Settings(
            RESUME_IMPORT_PYTHON_BINARY="python",
            RESUME_IMPORT_PYTHONPATH="",
            RESUME_IMPORT_CLI_MODULE="portfolio_cv_importer.api.cli.convert_source_to_portfolio",
            RESUME_IMPORT_WORKDIR=".",
            RESUME_IMPORT_TIMEOUT_SECONDS=17,
            RESUME_IMPORT_MAX_UPLOAD_BYTES=1024,
        )
    )


def test_resume_import_subprocess_failure_is_sanitized(monkeypatch: pytest.MonkeyPatch) -> None:
    """Не возвращает клиенту stderr и временные пути при ожидаемой ошибке конвертации."""

    def fail_conversion(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise subprocess.CalledProcessError(
            returncode=2,
            cmd=args[0],
            stderr="private resume text and /internal/path",
        )

    monkeypatch.setattr(subprocess, "run", fail_conversion)

    with pytest.raises(ResumeImportConversionError) as captured_error:
        _build_converter()._convert_resume_document(  # noqa: SLF001
            source_file_name="resume.md",
            document_bytes=b"# Resume",
            source_kind="resume_markdown",
        )

    assert str(captured_error.value) == "Resume document could not be converted to portfolio.v1."
    assert "private resume text" not in str(captured_error.value)
    assert "/internal/path" not in str(captured_error.value)


def test_resume_import_uses_safe_temp_name_and_configured_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Очищает путь из имени upload-файла и ограничивает время дочернего процесса."""

    observed_call: dict[str, object] = {}

    def complete_conversion(command, **kwargs):  # type: ignore[no-untyped-def]
        observed_call["command"] = command
        observed_call["timeout"] = kwargs.get("timeout")
        target_path = Path(command[-1])
        target_path.write_text(
            json.dumps({"version": "portfolio.v1", "draft": True}),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", complete_conversion)

    payload, source_kind = _build_converter()._convert_resume_document(  # noqa: SLF001
        source_file_name="../../private/resume.md",
        document_bytes=b"# Resume",
        source_kind="resume_markdown",
    )

    command = observed_call["command"]
    assert isinstance(command, list)
    source_path = Path(command[-2])
    target_path = Path(command[-1])
    assert source_path.name == "resume.md"
    assert source_path.parent == target_path.parent
    assert observed_call["timeout"] == 17
    assert payload["version"] == "portfolio.v1"
    assert source_kind == "resume_markdown"


def test_resume_import_timeout_is_mapped_to_safe_conversion_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Преобразует превышение лимита времени в ожидаемую клиентскую ошибку."""

    def time_out(command, **kwargs):  # type: ignore[no-untyped-def]
        raise subprocess.TimeoutExpired(command, timeout=kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", time_out)

    with pytest.raises(ResumeImportConversionError, match="configured time limit"):
        _build_converter()._convert_resume_document(  # noqa: SLF001
            source_file_name="resume.txt",
            document_bytes=b"Resume",
            source_kind="resume_text",
        )


async def test_resume_import_reads_and_normalizes_companion_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Возвращает защищённый report с digest фактически загруженных байт."""

    def complete_conversion(command, **kwargs):  # type: ignore[no-untyped-def]
        target_path = Path(command[-1])
        target_path.write_text(
            json.dumps(
                {
                    "version": "portfolio.v1",
                    "draft": True,
                    "profile": {
                        "displayName": {"ru": "Name", "en": "Name"},
                        "headline": {"ru": "Role", "en": "Role"},
                    },
                },
            ),
            encoding="utf-8",
        )
        report_path = target_path.with_name(
            target_path.name.replace(".portfolio.v1.json", ".portfolio.import.report.json"),
        )
        report_path.write_text(
            json.dumps(
                {
                    "reportVersion": "portfolio.import.report.v1",
                    "reportId": "report-from-subprocess",
                    "source": {
                        "fileName": "spoofed.txt",
                        "format": "resume_pdf",
                        "digestSha256": "0" * 64,
                        "protectedReference": "spoofed",
                    },
                    "baseVersion": None,
                    "detectedLayout": "functional",
                    "detectedSections": ["skills"],
                    "missingFields": [],
                    "conflicts": [],
                    "confidence": {"overall": 0.75, "fields": []},
                    "provenance": [],
                    "comparisons": [],
                    "warnings": [],
                    "validationErrors": [],
                },
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", complete_conversion)
    document_bytes = b"Alex Morgan\nSkills: Python"
    conversion_result = await _build_converter().convert_to_portfolio_payload(
        source_file_name="resume.txt",
        source_content_type="text/plain; charset=utf-8",
        document_bytes=document_bytes,
    )

    assert conversion_result.source_type == "resume_text"
    assert conversion_result.import_report["reportId"] == "report-from-subprocess"
    assert conversion_result.import_report["source"] == {
        "fileName": "resume.txt",
        "format": "resume_text",
        "digestSha256": hashlib.sha256(document_bytes).hexdigest(),
        "protectedReference": (
            f"import-source:sha256:{hashlib.sha256(document_bytes).hexdigest()}"
        ),
    }


def test_resume_import_rejects_spoofed_pdf_signature() -> None:
    """Не запускает extractor для файла с PDF extension и текстовым содержимым."""

    with pytest.raises(InvalidImportCandidateDocumentError, match="valid PDF signature"):
        _build_converter()._validate_source_document(  # noqa: SLF001
            "resume.pdf",
            b"plain text",
            source_content_type="application/pdf",
        )


def test_resume_import_rejects_mime_mismatch() -> None:
    """Отклоняет MIME, не соответствующий allow-list расширения."""

    with pytest.raises(InvalidImportCandidateDocumentError, match="MIME type"):
        _build_converter()._validate_source_document(  # noqa: SLF001
            "resume.txt",
            b"plain text",
            source_content_type="image/png",
        )


def test_resume_import_rejects_document_above_backend_limit() -> None:
    """Дублирует size guard на application boundary converter-а."""

    with pytest.raises(ImportCandidateUploadTooLargeError):
        _build_converter()._validate_source_document(  # noqa: SLF001
            "resume.txt",
            b"x" * 1025,
            source_content_type="text/plain",
        )


def test_resume_import_accepts_docx_and_odt_source_kinds() -> None:
    """Распознаёт обязательные офисные форматы до subprocess-конвертации."""

    converter = _build_converter()
    assert converter._validate_source_document(  # noqa: SLF001
        "resume.docx",
        b"PK\x03\x04docx",
        source_content_type=(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
    ) == "resume_docx"
    assert converter._validate_source_document(  # noqa: SLF001
        "resume.odt",
        b"PK\x03\x04odt",
        source_content_type="application/vnd.oasis.opendocument.text",
    ) == "resume_odt"
