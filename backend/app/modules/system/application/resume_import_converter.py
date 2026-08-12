"""Адаптер конвертации resume-like документов в `portfolio.v1`."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.config.settings import Settings
from app.modules.content.application.asset_bundle import extract_bundled_assets
from app.modules.system.application.bundle_payloads import extract_portfolio_payload
from app.modules.system.application.import_report import (
    build_portfolio_document_import_report,
    normalize_import_report,
)
from app.modules.system.errors import (
    ImportCandidateUploadTooLargeError,
    InvalidImportCandidateDocumentError,
    ResumeImportConversionError,
)

_ALLOWED_MIME_TYPES_BY_EXTENSION = {
    ".docx": {
        "application/octet-stream",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    },
    ".htm": {"application/octet-stream", "text/html", "text/plain"},
    ".html": {"application/octet-stream", "text/html", "text/plain"},
    ".json": {"application/json", "application/octet-stream", "text/json", "text/plain"},
    ".markdown": {"application/octet-stream", "text/markdown", "text/plain"},
    ".md": {"application/octet-stream", "text/markdown", "text/plain"},
    ".odt": {"application/octet-stream", "application/vnd.oasis.opendocument.text"},
    ".pdf": {"application/octet-stream", "application/pdf"},
    ".text": {"application/octet-stream", "text/plain"},
    ".txt": {"application/octet-stream", "text/plain"},
}
_ZIP_MAGIC = b"PK\x03\x04"


@dataclass(slots=True, frozen=True)
class ResumeImportConversionResult:
    """Типизированный результат converter-а для staged import workflow."""

    payload: dict[str, object]
    source_type: str
    bundled_assets: list[dict[str, object]]
    import_report: dict[str, object]


class ResumeImportConverter:
    """Нормализует входной документ в raw `portfolio.v1` через Python CLI и optional C++ PDF extractor."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def convert_to_portfolio_payload(
        self,
        *,
        source_file_name: str,
        document_bytes: bytes,
        source_content_type: str | None = None,
    ) -> ResumeImportConversionResult:
        """Конвертирует проверенный документ в payload, assets и Import Report."""

        source_kind = self._validate_source_document(
            source_file_name,
            document_bytes,
            source_content_type=source_content_type,
        )
        source_digest_sha256 = hashlib.sha256(document_bytes).hexdigest()
        if source_kind == "json_document":
            try:
                parsed_document = json.loads(document_bytes.decode("utf-8-sig"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise InvalidImportCandidateDocumentError(
                    "Import candidate JSON could not be decoded.",
                ) from error
            if not isinstance(parsed_document, dict):
                raise InvalidImportCandidateDocumentError(
                    "Import candidate JSON document must be an object.",
                )

            candidate_payload = extract_portfolio_payload(parsed_document)
            resolved_source_kind = self._detect_json_source_kind(parsed_document)
            return ResumeImportConversionResult(
                payload=candidate_payload,
                source_type=resolved_source_kind,
                bundled_assets=extract_bundled_assets(parsed_document),
                import_report=build_portfolio_document_import_report(
                    candidate_payload,
                    source_file_name=source_file_name,
                    source_type=resolved_source_kind,
                    source_digest_sha256=source_digest_sha256,
                ),
            )

        converted_payload, converted_source_kind, import_report = await asyncio.to_thread(
            self._convert_resume_document_with_report,
            source_file_name,
            document_bytes,
            source_kind,
        )
        return ResumeImportConversionResult(
            payload=converted_payload,
            source_type=converted_source_kind,
            bundled_assets=[],
            import_report=import_report,
        )

    def _convert_resume_document(
        self,
        source_file_name: str,
        document_bytes: bytes,
        source_kind: str,
    ) -> tuple[dict[str, object], str]:
        """Совместимый helper, возвращающий прежнюю пару payload/source kind."""

        converted_payload, converted_source_kind, _ = self._convert_resume_document_with_report(
            source_file_name,
            document_bytes,
            source_kind,
        )
        return converted_payload, converted_source_kind

    def _convert_resume_document_with_report(
        self,
        source_file_name: str,
        document_bytes: bytes,
        source_kind: str,
    ) -> tuple[dict[str, object], str, dict[str, object]]:
        """Запускает Python CLI и читает draft с отдельным import report."""

        if not self._settings.resume_import_python_binary.strip():
            raise ValueError("RESUME_IMPORT_PYTHON_BINARY must not be blank.")

        if not self._settings.resume_import_cli_module.strip():
            raise ValueError("RESUME_IMPORT_CLI_MODULE must not be blank.")

        with tempfile.TemporaryDirectory(prefix="portfolio-resume-import-") as temporary_directory:
            temporary_root = Path(temporary_directory)
            safe_source_file_name = Path(source_file_name.replace("\\", "/")).name
            if safe_source_file_name in {"", ".", ".."}:
                raise ValueError("Import candidate file name is invalid.")

            source_path = temporary_root / safe_source_file_name
            target_path = temporary_root / f"{Path(safe_source_file_name).stem}.portfolio.v1.json"
            report_path = temporary_root / (
                f"{Path(safe_source_file_name).stem}.portfolio.import.report.json"
            )
            source_path.write_bytes(document_bytes)

            try:
                subprocess.run(
                    [
                        self._settings.resume_import_python_binary,
                        "-m",
                        self._settings.resume_import_cli_module,
                        str(source_path),
                        str(target_path),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=self._settings.resume_import_timeout_seconds,
                    cwd=self._resolve_workdir(),
                    env=self._build_process_environment(),
                )
            except subprocess.CalledProcessError as error:
                raise ResumeImportConversionError() from error
            except subprocess.TimeoutExpired as error:
                raise ResumeImportConversionError(
                    "Resume document conversion exceeded the configured time limit.",
                ) from error

            if not target_path.exists():
                raise ResumeImportConversionError(
                    "Resume importer did not produce a portfolio.v1 document.",
                )

            try:
                parsed_document = json.loads(target_path.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise ResumeImportConversionError(
                    "Resume importer produced an invalid portfolio.v1 document.",
                ) from error
            if not isinstance(parsed_document, dict):
                raise ResumeImportConversionError(
                    "Resume importer must produce a JSON object.",
                )

            candidate_payload = extract_portfolio_payload(parsed_document)
            raw_import_report: object = None
            if report_path.exists():
                try:
                    raw_import_report = json.loads(report_path.read_text(encoding="utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as error:
                    raise ResumeImportConversionError(
                        "Resume importer produced an invalid import report.",
                    ) from error
            normalized_import_report = normalize_import_report(
                raw_import_report,
                candidate_payload=candidate_payload,
                source_file_name=safe_source_file_name,
                source_type=source_kind,
                source_digest_sha256=hashlib.sha256(document_bytes).hexdigest(),
            )

        return candidate_payload, source_kind, normalized_import_report

    def _build_process_environment(self) -> dict[str, str]:
        """Собирает окружение subprocess для Python importer и optional native PDF binary."""

        process_environment = dict(os.environ)

        if self._settings.resume_import_pythonpath.strip():
            resolved_pythonpath = str(self._resolve_relative_path(self._settings.resume_import_pythonpath))
            current_pythonpath = process_environment.get("PYTHONPATH", "").strip()
            process_environment["PYTHONPATH"] = (
                f"{resolved_pythonpath}{os.pathsep}{current_pythonpath}" if current_pythonpath else resolved_pythonpath
            )

        if self._settings.resume_import_native_pdf_binary.strip():
            process_environment["PORTFOLIO_RESUME_NATIVE_PDF_BINARY"] = str(
                self._resolve_relative_path(self._settings.resume_import_native_pdf_binary),
            )

        return process_environment

    def _resolve_workdir(self) -> str:
        """Возвращает рабочую директорию запуска importer subprocess."""

        return str(self._resolve_relative_path(self._settings.resume_import_workdir))

    def _resolve_relative_path(self, configured_path: str) -> Path:
        """Нормализует путь относительно корня текущего workspace."""

        candidate_path = Path(configured_path)
        if candidate_path.is_absolute():
            return candidate_path

        return (Path.cwd() / candidate_path).resolve()

    def _detect_source_kind(self, source_file_name: str) -> str:
        """Определяет тип источника по расширению и, при необходимости, по содержимому."""

        source_extension = Path(source_file_name).suffix.lower()
        if source_extension == ".pdf":
            return "resume_pdf"

        if source_extension == ".docx":
            return "resume_docx"

        if source_extension == ".odt":
            return "resume_odt"

        if source_extension in {".md", ".markdown"}:
            return "resume_markdown"

        if source_extension in {".txt", ".text"}:
            return "resume_text"

        if source_extension in {".html", ".htm"}:
            return "resume_html"

        if source_extension != ".json":
            raise ValueError(f"Unsupported import candidate format: '{source_extension or source_file_name}'.")

        return "json_document"

    def _validate_source_document(
        self,
        source_file_name: str,
        document_bytes: bytes,
        *,
        source_content_type: str | None,
    ) -> str:
        """Проверяет размер, extension, MIME и magic до запуска extractor-а."""

        if not document_bytes:
            raise InvalidImportCandidateDocumentError("Import candidate file is empty.")
        if len(document_bytes) > self._settings.resume_import_max_upload_bytes:
            raise ImportCandidateUploadTooLargeError(
                self._settings.resume_import_max_upload_bytes,
            )

        source_extension = Path(source_file_name).suffix.lower()
        source_kind = self._detect_source_kind(source_file_name)
        normalized_content_type = (source_content_type or "").split(";", 1)[0].strip().casefold()
        allowed_content_types = _ALLOWED_MIME_TYPES_BY_EXTENSION.get(source_extension, set())
        if normalized_content_type and normalized_content_type not in allowed_content_types:
            raise InvalidImportCandidateDocumentError(
                "Import candidate MIME type does not match its file extension.",
            )

        self._validate_source_magic(source_extension, document_bytes)
        return source_kind

    def _validate_source_magic(self, source_extension: str, document_bytes: bytes) -> None:
        """Отклоняет extension spoofing и пустой текстовый документ."""

        if source_extension == ".pdf":
            if not document_bytes.startswith(b"%PDF-"):
                raise InvalidImportCandidateDocumentError(
                    "PDF import candidate does not contain a valid PDF signature.",
                )
            return

        if source_extension in {".docx", ".odt"}:
            if not document_bytes.startswith(_ZIP_MAGIC):
                raise InvalidImportCandidateDocumentError(
                    "Office import candidate does not contain a valid ZIP signature.",
                )
            return

        try:
            decoded_text = document_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise InvalidImportCandidateDocumentError(
                "Text import candidate must use UTF-8 encoding.",
            ) from error
        if not decoded_text.strip() or "\x00" in decoded_text:
            raise InvalidImportCandidateDocumentError(
                "Text import candidate is empty or contains binary data.",
            )
        if source_extension == ".json" and not decoded_text.lstrip().startswith("{"):
            raise InvalidImportCandidateDocumentError(
                "JSON import candidate must contain an object.",
            )

    def _detect_json_source_kind(self, document_payload: dict[str, object]) -> str:
        """Различает raw `portfolio.v1` и bundle JSON для корректного audit/source tracking."""

        snapshot_block = document_payload.get("snapshot")
        if isinstance(snapshot_block, dict):
            nested_payload = snapshot_block.get("payload")
            if isinstance(nested_payload, dict):
                return "import_bundle"

        version = document_payload.get("version")
        if version == "portfolio.v1":
            return "portfolio_json"

        raise ValueError("Provided JSON document is neither a portfolio bundle nor a raw portfolio.v1 payload.")
