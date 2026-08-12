"""Доменные модели import/export контура."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from portfolio_cv_importer.domain.constants import IMPORT_REPORT_VERSION


@dataclass(slots=True, frozen=True)
class SourceDocument:
    """Входной документ импорта в одном из поддерживаемых форматов."""

    source_path: Path
    source_format: str
    source_bytes: bytes


@dataclass(slots=True, frozen=True)
class TargetDocument:
    """Целевой документ экспорта."""

    target_path: Path
    target_format: str


@dataclass(slots=True, frozen=True)
class ResumeEntry:
    """Склеенный пункт резюме после нормализации строк."""

    text: str
    period: str
    lines: list[str] = field(default_factory=list)


@dataclass(slots=True, frozen=True)
class ResumeSections:
    """Секции резюме после грубого структурного разбора."""

    location_ru: str
    location_en: str
    education_lines: list[str]
    experience_lines: list[str]
    project_lines: list[str]
    study_project_lines: list[str]
    header_lines: list[str] = field(default_factory=list)
    section_lines: dict[str, list[str]] = field(default_factory=dict)
    detected_layout: str = "unstructured"


@dataclass(slots=True, frozen=True)
class ImportReportIssue:
    """Структурированное замечание отчёта без копирования персонального значения."""

    code: str
    message: str
    path: str | None = None
    details: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        """Сериализует замечание в стабильный camelCase API-контракт."""

        serialized_issue: dict[str, object] = {
            "code": self.code,
            "message": self.message,
        }
        if self.path is not None:
            serialized_issue["path"] = self.path
        if self.details:
            serialized_issue["details"] = self.details
        return serialized_issue


@dataclass(slots=True, frozen=True)
class ImportFieldConfidence:
    """Оценка уверенности для одного пути итогового `portfolio.v1`."""

    path: str
    score: float
    basis: str

    def to_dict(self) -> dict[str, object]:
        """Сериализует оценку уверенности без исходного персонального текста."""

        return {
            "path": self.path,
            "score": self.score,
            "basis": self.basis,
        }


@dataclass(slots=True, frozen=True)
class ImportValueProvenance:
    """Описывает источник одного скалярного значения импортированного payload."""

    path: str
    source_kind: str
    source_section: str
    source_reference: str

    def to_dict(self) -> dict[str, object]:
        """Сериализует provenance в формат отчёта импорта."""

        return {
            "path": self.path,
            "sourceKind": self.source_kind,
            "sourceSection": self.source_section,
            "sourceReference": self.source_reference,
        }


@dataclass(slots=True, frozen=True)
class ImportReport:
    """Полный машинно-читаемый отчёт предварительного импорта CV.

    Отчёт хранит только пути, классификацию и диагностические сообщения. Сами
    извлечённые персональные значения остаются в закрытом draft-артефакте и не
    дублируются в диагностике или логах.
    """

    report_id: str
    source_file_name: str
    source_format: str
    source_digest_sha256: str
    protected_source_reference: str
    detected_layout: str
    detected_sections: list[str]
    missing_fields: list[ImportReportIssue]
    conflicts: list[ImportReportIssue]
    confidence_overall: float
    field_confidence: list[ImportFieldConfidence]
    provenance: list[ImportValueProvenance]
    warnings: list[ImportReportIssue]
    validation_errors: list[ImportReportIssue]
    report_version: str = IMPORT_REPORT_VERSION

    def to_dict(self) -> dict[str, object]:
        """Сериализует отчёт в версионированный JSON-контракт."""

        return {
            "reportVersion": self.report_version,
            "reportId": self.report_id,
            "source": {
                "fileName": self.source_file_name,
                "format": self.source_format,
                "digestSha256": self.source_digest_sha256,
                "protectedReference": self.protected_source_reference,
            },
            "baseVersion": None,
            "detectedLayout": self.detected_layout,
            "detectedSections": self.detected_sections,
            "foundSections": self.detected_sections,
            "missingFields": [issue.to_dict() for issue in self.missing_fields],
            "conflicts": [issue.to_dict() for issue in self.conflicts],
            "confidence": {
                "overall": self.confidence_overall,
                "fields": [confidence.to_dict() for confidence in self.field_confidence],
            },
            "provenance": [provenance.to_dict() for provenance in self.provenance],
            "warnings": [issue.to_dict() for issue in self.warnings],
            "validationErrors": [issue.to_dict() for issue in self.validation_errors],
            "comparisons": [],
        }


@dataclass(slots=True, frozen=True)
class ConversionResult:
    """Результат нормализации входного документа в `portfolio.v1`."""

    payload: dict[str, Any]
    source_format: str
    warnings: list[str]
    report: ImportReport
