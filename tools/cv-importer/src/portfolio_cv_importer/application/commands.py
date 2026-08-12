"""Application-команды import/export контура."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True, frozen=True)
class ConvertSourceToPortfolioCommand:
    """Команда конвертации исходника в draft и отдельный import report.

    `report_path` можно не передавать: application-сервис выберет совместимое
    имя рядом с целевым `portfolio.v1` документом.
    """

    source_path: Path
    target_path: Path
    report_path: Path | None = None


@dataclass(slots=True, frozen=True)
class ExportPortfolioDocumentCommand:
    """Команда экспорта `portfolio.v1` в bundle или resume-like формат."""

    source_path: Path
    target_path: Path
    target_format: str | None = None
