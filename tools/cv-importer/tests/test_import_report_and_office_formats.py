"""Тесты Import Report и stdlib extractors для DOCX/ODT."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from portfolio_cv_importer.application.commands import ConvertSourceToPortfolioCommand
from portfolio_cv_importer.application.service import (
    CvImportExportService,
    resolve_import_report_path,
)
from portfolio_cv_importer.domain.constants import (
    SOURCE_FORMAT_RESUME_DOCX,
    SOURCE_FORMAT_RESUME_ODT,
)
from portfolio_cv_importer.errors import EmptyResumeDocumentError, InvalidOfficeDocumentError


class ImportReportAndOfficeFormatsTestCase(unittest.TestCase):
    """Проверяет два офисных формата и обязательные поля report-контракта."""

    def setUp(self) -> None:
        """Создаёт stateless application-сервис для каждого теста."""

        self.service = CvImportExportService()

    def test_docx_conversion_builds_payload_and_structured_report(self) -> None:
        """Извлекает DOCX и формирует digest, confidence и provenance."""

        document_bytes = _build_docx_document(
            [
                "Alex Morgan",
                "Platform Engineer",
                "Technical skills: Python, PostgreSQL",
                "Professional experience",
                "Example Systems",
                "Senior Engineer",
                "2022 - Present",
                "Education",
                "Example University",
                "2018 - 2022",
            ],
        )

        conversion_result = self.service.convert_source_bytes_to_portfolio(
            source_file_name="resume.docx",
            source_bytes=document_bytes,
        )
        report_payload = conversion_result.report.to_dict()

        self.assertEqual(conversion_result.source_format, SOURCE_FORMAT_RESUME_DOCX)
        self.assertEqual(report_payload["reportVersion"], "portfolio.import.report.v1")
        self.assertTrue(report_payload["reportId"])
        self.assertEqual(
            report_payload["source"]["digestSha256"],
            hashlib.sha256(document_bytes).hexdigest(),
        )
        self.assertEqual(report_payload["source"]["format"], SOURCE_FORMAT_RESUME_DOCX)
        self.assertIn("experience", report_payload["detectedSections"])
        self.assertGreater(report_payload["confidence"]["overall"], 0.0)
        self.assertTrue(report_payload["provenance"])
        self.assertEqual(report_payload["validationErrors"], [])
        self.assertEqual(conversion_result.payload["profile"]["avatarAsset"], "")
        self.assertEqual(conversion_result.payload["seo"]["openGraphImage"], "")
        self.assertNotIn("Highload architecture", conversion_result.payload["skills"]["focusAreas"])

    def test_odt_conversion_reads_headings_and_paragraphs(self) -> None:
        """Извлекает ODT content.xml и сохраняет layout в report."""

        document_bytes = _build_odt_document(
            [
                "Иван Петров",
                "Системный аналитик",
                "Опыт работы",
                "Компания Пример",
                "Аналитик",
                "2023 - настоящее время",
                "Навыки: SQL; BPMN",
            ],
        )

        conversion_result = self.service.convert_source_bytes_to_portfolio(
            source_file_name="resume.odt",
            source_bytes=document_bytes,
        )
        report_payload = conversion_result.report.to_dict()

        self.assertEqual(conversion_result.source_format, SOURCE_FORMAT_RESUME_ODT)
        self.assertEqual(conversion_result.payload["profile"]["displayName"]["ru"], "Иван Петров")
        self.assertIn(report_payload["detectedLayout"], {"chronological", "combination"})
        self.assertIn("skills", report_payload["detectedSections"])

    def test_report_lists_missing_fields_and_unresolved_localization(self) -> None:
        """Не скрывает неполноту и неоднозначность автоперевода."""

        source_bytes = (
            b"Alex Morgan\nPlatform Engineer\nExperience\nExample Systems\n"
            b"Engineer\n2024 - Present\n"
        )
        conversion_result = self.service.convert_source_bytes_to_portfolio(
            source_file_name="resume.txt",
            source_bytes=source_bytes,
        )
        report_payload = conversion_result.report.to_dict()

        missing_paths = {entry["path"] for entry in report_payload["missingFields"]}
        conflict_codes = {entry["code"] for entry in report_payload["conflicts"]}
        provenance_paths = {entry["path"] for entry in report_payload["provenance"]}
        self.assertIn("/profile/contacts", missing_paths)
        self.assertIn("UNRESOLVED_LOCALIZATION", conflict_codes)
        self.assertIn("/profile/displayName/ru", provenance_paths)
        self.assertEqual(report_payload["baseVersion"], None)
        self.assertEqual(report_payload["comparisons"], [])

    def test_cli_service_writes_companion_report(self) -> None:
        """Записывает draft и отдельный report рядом с ним."""

        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_root = Path(temporary_directory)
            source_path = temporary_root / "resume.txt"
            target_path = temporary_root / "resume.portfolio.v1.json"
            source_path.write_text(
                "Alex Morgan\nPlatform Engineer\nSkills: Python, SQL\n",
                encoding="utf-8",
            )

            self.service.convert_source_to_portfolio(
                ConvertSourceToPortfolioCommand(
                    source_path=source_path,
                    target_path=target_path,
                ),
            )

            report_path = resolve_import_report_path(target_path)
            self.assertTrue(target_path.exists())
            self.assertTrue(report_path.exists())
            report_payload = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report_payload["reportVersion"], "portfolio.import.report.v1")

    def test_empty_pdf_extraction_is_rejected(self) -> None:
        """Не создаёт правдоподобный draft из PDF без извлекаемого текста."""

        with self.assertRaises(EmptyResumeDocumentError):
            self.service.convert_source_bytes_to_portfolio(
                source_file_name="empty.pdf",
                source_bytes=b"%PDF-1.4\n%%EOF",
            )

    def test_docx_rejects_delayed_doctype_declaration(self) -> None:
        """Не позволяет обойти запрет DTD длинным XML-префиксом."""

        document_xml = (
            b" " * 5000
            + b'<!DOCTYPE document [<!ENTITY secret "private">]>'
            + b'<w:document xmlns:w="urn:test"><w:body><w:p>&secret;</w:p></w:body></w:document>'
        )
        archive_buffer = BytesIO()
        with ZipFile(archive_buffer, mode="w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", document_xml)

        with self.assertRaises(InvalidOfficeDocumentError):
            self.service.convert_source_bytes_to_portfolio(
                source_file_name="unsafe.docx",
                source_bytes=archive_buffer.getvalue(),
            )


def _build_docx_document(paragraphs: list[str]) -> bytes:
    """Создаёт минимальный DOCX fixture только средствами stdlib."""

    paragraph_xml = "".join(
        f"<w:p><w:r><w:t>{_escape_xml_text(paragraph)}</w:t></w:r></w:p>"
        for paragraph in paragraphs
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{paragraph_xml}</w:body></w:document>"
    ).encode()
    archive_buffer = BytesIO()
    with ZipFile(archive_buffer, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document_xml)
    return archive_buffer.getvalue()


def _build_odt_document(paragraphs: list[str]) -> bytes:
    """Создаёт минимальный ODT fixture с обязательным MIME member."""

    paragraph_xml = "".join(
        f"<text:p>{_escape_xml_text(paragraph)}</text:p>"
        for paragraph in paragraphs
    )
    content_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        f"<office:body><office:text>{paragraph_xml}</office:text></office:body>"
        "</office:document-content>"
    ).encode()
    archive_buffer = BytesIO()
    with ZipFile(archive_buffer, mode="w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text", compress_type=ZIP_STORED)
        archive.writestr("content.xml", content_xml, compress_type=ZIP_DEFLATED)
    return archive_buffer.getvalue()


def _escape_xml_text(value: str) -> str:
    """Экранирует текст тестового XML без внешней зависимости."""

    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


if __name__ == "__main__":
    unittest.main()
