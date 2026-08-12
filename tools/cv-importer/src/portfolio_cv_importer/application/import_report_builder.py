"""Построение структурированного отчёта предварительного импорта CV."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

from portfolio_cv_importer.domain.constants import (
    PORTFOLIO_VERSION,
    SOURCE_FORMAT_PORTFOLIO_BUNDLE,
    SOURCE_FORMAT_PORTFOLIO_JSON,
)
from portfolio_cv_importer.domain.models import (
    ImportFieldConfidence,
    ImportReport,
    ImportReportIssue,
    ImportValueProvenance,
    ResumeSections,
)

_DOCUMENT_SOURCE_FORMATS = {
    SOURCE_FORMAT_PORTFOLIO_BUNDLE,
    SOURCE_FORMAT_PORTFOLIO_JSON,
}
_DEFAULT_TEMPLATE_SECTIONS = {"accessibility", "legal", "localization", "themes"}
_DERIVED_FIELD_NAMES = {"draft", "featured", "id", "needsManualReview", "slug", "status", "version"}
_PLACEHOLDER_MARKERS = (
    "not detected",
    "requires review",
    "требует проверки",
    "не распознано",
)


def build_import_report(
    candidate_payload: dict[str, object],
    *,
    source_file_name: str,
    source_format: str,
    source_digest_sha256: str,
    resume_sections: ResumeSections | None = None,
) -> ImportReport:
    """Строит полный report для raw portfolio или извлечённого резюме.

    Функция не включает в отчёт сами значения полей. Это сохраняет полезность
    provenance и диагностики, не дублируя персональные данные в логоподобном
    артефакте. Для каждого скалярного значения сохраняется только JSON-путь и
    классифицированная ссылка на исходную секцию.
    """

    safe_source_file_name = _sanitize_source_file_name(source_file_name)
    detected_layout = _resolve_detected_layout(candidate_payload, resume_sections)
    detected_sections = _resolve_detected_sections(candidate_payload, resume_sections)
    provenance, field_confidence = _build_provenance(
        candidate_payload,
        source_file_name=safe_source_file_name,
        source_format=source_format,
    )
    missing_fields = _find_missing_fields(candidate_payload)
    conflicts = _find_conflicts(candidate_payload, source_format=source_format)
    validation_errors = _validate_candidate_payload(candidate_payload)
    warnings = _build_warnings(
        candidate_payload,
        detected_sections=detected_sections,
        missing_fields=missing_fields,
        conflicts=conflicts,
    )
    confidence_overall = _calculate_overall_confidence(field_confidence, provenance)

    return ImportReport(
        report_id=str(uuid4()),
        source_file_name=safe_source_file_name,
        source_format=source_format,
        source_digest_sha256=source_digest_sha256,
        protected_source_reference=f"import-source:sha256:{source_digest_sha256}",
        detected_layout=detected_layout,
        detected_sections=detected_sections,
        missing_fields=missing_fields,
        conflicts=conflicts,
        confidence_overall=confidence_overall,
        field_confidence=field_confidence,
        provenance=provenance,
        warnings=warnings,
        validation_errors=validation_errors,
    )


def _build_provenance(
    candidate_payload: dict[str, object],
    *,
    source_file_name: str,
    source_format: str,
) -> tuple[list[ImportValueProvenance], list[ImportFieldConfidence]]:
    """Сопоставляет каждый скалярный путь с источником и confidence-score."""

    provenance_entries: list[ImportValueProvenance] = []
    confidence_entries: list[ImportFieldConfidence] = []
    for field_path in _iter_scalar_paths(candidate_payload):
        source_kind, source_section, confidence_score, confidence_basis = _classify_field_source(
            field_path,
            source_format=source_format,
        )
        provenance_entries.append(
            ImportValueProvenance(
                path=field_path,
                source_kind=source_kind,
                source_section=source_section,
                source_reference=f"{source_file_name}#{source_section}",
            ),
        )
        confidence_entries.append(
            ImportFieldConfidence(
                path=field_path,
                score=confidence_score,
                basis=confidence_basis,
            ),
        )
    return provenance_entries, confidence_entries


def _classify_field_source(
    field_path: str,
    *,
    source_format: str,
) -> tuple[str, str, float, str]:
    """Определяет происхождение поля без знания конкретного шаблона резюме."""

    path_segments = [segment for segment in field_path.split("/") if segment]
    top_level_section = path_segments[0].split("@id=", 1)[0] if path_segments else "document"
    final_segment = path_segments[-1].split("@id=", 1)[0] if path_segments else ""

    if source_format in _DOCUMENT_SOURCE_FORMATS:
        return "source_document", top_level_section, 1.0, "validated_portfolio_document"

    if top_level_section in _DEFAULT_TEMPLATE_SECTIONS:
        return "importer_default", top_level_section, 1.0, "default_portfolio_template"

    if top_level_section == "importMetadata" or final_segment in _DERIVED_FIELD_NAMES:
        return "importer_derived", top_level_section, 1.0, "deterministic_import_rule"

    if top_level_section == "profile":
        if final_segment in {"avatarAsset", "avatarAssetId"}:
            return "importer_default", top_level_section, 1.0, "default_portfolio_template"
        profile_section = _classify_profile_source_section(path_segments)
        confidence_score = 0.95 if "contacts" in path_segments else 0.78
        return "source_document", profile_section, confidence_score, "resume_header_or_profile_heuristic"

    if top_level_section in {"education", "experience", "projects", "skills"}:
        return "source_document", top_level_section, 0.72, "semantic_section_mapping"

    return "importer_derived", top_level_section, 0.85, "deterministic_import_rule"


def _classify_profile_source_section(path_segments: list[str]) -> str:
    """Различает header-контакты и текст профильной секции."""

    if any(segment in {"displayName", "headline", "contacts", "location"} for segment in path_segments):
        return "header"
    return "summary"


def _find_missing_fields(candidate_payload: dict[str, object]) -> list[ImportReportIssue]:
    """Находит отсутствующие обязательные и рекомендуемые данные CV."""

    missing_fields: list[ImportReportIssue] = []
    profile = candidate_payload.get("profile")
    profile_payload = profile if isinstance(profile, dict) else {}

    field_checks = (
        ("/profile/displayName", _has_localized_value(profile_payload.get("displayName")), True),
        ("/profile/headline", _has_localized_value(profile_payload.get("headline")), True),
        ("/profile/location", _has_localized_value(profile_payload.get("location")), False),
        ("/profile/contacts", _has_nonempty_list(profile_payload.get("contacts")), False),
        ("/experience", _has_nonempty_list(candidate_payload.get("experience")), False),
        ("/education", _has_nonempty_list(candidate_payload.get("education")), False),
        ("/skills/focusAreas", _has_nested_nonempty_list(candidate_payload, "skills", "focusAreas"), False),
        ("/projects", _has_nonempty_list(candidate_payload.get("projects")), False),
    )
    for field_path, is_present, is_required in field_checks:
        if is_present:
            continue
        missing_fields.append(
            ImportReportIssue(
                code="MISSING_IMPORT_FIELD",
                message="The source document did not provide a usable value for this field.",
                path=field_path,
                details={"required": is_required},
            ),
        )

    missing_fields.extend(_find_missing_entry_fields(candidate_payload))
    return missing_fields


def _find_missing_entry_fields(candidate_payload: dict[str, object]) -> list[ImportReportIssue]:
    """Проверяет ключевые поля внутри распознанных карточек опыта и образования."""

    missing_entry_fields: list[ImportReportIssue] = []
    entry_specs = {
        "experience": ("company", "role"),
        "education": ("title",),
        "projects": ("title", "summary"),
    }
    for section_name, required_fields in entry_specs.items():
        section_value = candidate_payload.get(section_name)
        if not isinstance(section_value, list):
            continue
        for entry_index, entry in enumerate(section_value):
            if not isinstance(entry, dict):
                continue
            entry_path = _build_list_entry_path(section_name, entry, entry_index)
            for field_name in required_fields:
                if _has_localized_value(entry.get(field_name)):
                    continue
                missing_entry_fields.append(
                    ImportReportIssue(
                        code="MISSING_IMPORT_FIELD",
                        message="The recognized entry requires this field to be completed manually.",
                        path=f"{entry_path}/{field_name}",
                        details={"required": True},
                    ),
                )
    return missing_entry_fields


def _find_conflicts(
    candidate_payload: dict[str, object],
    *,
    source_format: str,
) -> list[ImportReportIssue]:
    """Отмечает неоднозначности, которые нельзя безопасно разрешить автоматически."""

    if source_format in _DOCUMENT_SOURCE_FORMATS:
        return []

    conflict_entries: list[ImportReportIssue] = []
    for localized_path in _iter_identical_localized_paths(candidate_payload):
        conflict_entries.append(
            ImportReportIssue(
                code="UNRESOLVED_LOCALIZATION",
                message="Both locales contain the same source text; translation requires manual review.",
                path=localized_path,
                details={"resolution": "manual_review"},
            ),
        )
    return conflict_entries


def _validate_candidate_payload(candidate_payload: dict[str, object]) -> list[ImportReportIssue]:
    """Выполняет безопасную структурную валидацию до применения candidate."""

    validation_errors: list[ImportReportIssue] = []
    if candidate_payload.get("version") != PORTFOLIO_VERSION:
        validation_errors.append(
            ImportReportIssue(
                code="INVALID_PORTFOLIO_VERSION",
                message="Candidate version must be 'portfolio.v1'.",
                path="/version",
            ),
        )
    if not isinstance(candidate_payload.get("profile"), dict):
        validation_errors.append(
            ImportReportIssue(
                code="INVALID_PROFILE_BLOCK",
                message="Candidate profile must be an object.",
                path="/profile",
            ),
        )

    for list_field in ("education", "experience", "projects"):
        list_value = candidate_payload.get(list_field)
        if list_value is not None and not isinstance(list_value, list):
            validation_errors.append(
                ImportReportIssue(
                    code="INVALID_SECTION_TYPE",
                    message="Candidate section must be an array.",
                    path=f"/{list_field}",
                    details={"expectedType": "array"},
                ),
            )
    return validation_errors


def _build_warnings(
    candidate_payload: dict[str, object],
    *,
    detected_sections: list[str],
    missing_fields: list[ImportReportIssue],
    conflicts: list[ImportReportIssue],
) -> list[ImportReportIssue]:
    """Формирует компактные предупреждения верхнего уровня отчёта."""

    warning_entries: list[ImportReportIssue] = []
    if candidate_payload.get("needsManualReview") is True:
        warning_entries.append(
            ImportReportIssue(
                code="MANUAL_REVIEW_REQUIRED",
                message="Candidate must be reviewed before it can replace draft fields.",
            ),
        )
    if not detected_sections:
        warning_entries.append(
            ImportReportIssue(
                code="NO_SECTIONS_DETECTED",
                message="No semantic resume sections were detected.",
            ),
        )
    if missing_fields:
        warning_entries.append(
            ImportReportIssue(
                code="MISSING_FIELDS_DETECTED",
                message="Some portfolio fields were not found in the source document.",
                details={"count": len(missing_fields)},
            ),
        )
    if conflicts:
        warning_entries.append(
            ImportReportIssue(
                code="CONFLICTS_REQUIRE_REVIEW",
                message="Some extracted values require an explicit manual decision.",
                details={"count": len(conflicts)},
            ),
        )
    return warning_entries


def _resolve_detected_layout(
    candidate_payload: dict[str, object],
    resume_sections: ResumeSections | None,
) -> str:
    """Возвращает layout parser-а или стабильный тип готового portfolio-документа."""

    if resume_sections is not None:
        return resume_sections.detected_layout
    import_metadata = candidate_payload.get("importMetadata")
    if isinstance(import_metadata, dict):
        detected_layout = import_metadata.get("detectedLayout")
        if isinstance(detected_layout, str) and detected_layout:
            return detected_layout
    return "portfolio_document"


def _resolve_detected_sections(
    candidate_payload: dict[str, object],
    resume_sections: ResumeSections | None,
) -> list[str]:
    """Возвращает найденные parser-ом секции в стабильном порядке."""

    if resume_sections is not None:
        return sorted(resume_sections.section_lines)
    import_metadata = candidate_payload.get("importMetadata")
    if isinstance(import_metadata, dict):
        detected_sections = import_metadata.get("detectedSections")
        if isinstance(detected_sections, list):
            return sorted(entry for entry in detected_sections if isinstance(entry, str))
    return sorted(
        section_name
        for section_name in ("profile", "experience", "education", "projects", "skills")
        if section_name in candidate_payload
    )


def _calculate_overall_confidence(
    field_confidence: list[ImportFieldConfidence],
    provenance: list[ImportValueProvenance],
) -> float:
    """Усредняет confidence только для значений из исходного документа."""

    source_scores = [
        confidence.score
        for confidence, provenance_entry in zip(field_confidence, provenance, strict=True)
        if provenance_entry.source_kind == "source_document"
    ]
    if not source_scores:
        return 0.0
    return round(sum(source_scores) / len(source_scores), 4)


def _iter_scalar_paths(value: object, current_path: str = "") -> Iterator[str]:
    """Обходит payload и возвращает JSON-путь каждого скалярного значения."""

    if isinstance(value, dict):
        for key in sorted(value):
            escaped_key = _escape_path_segment(str(key))
            yield from _iter_scalar_paths(value[key], f"{current_path}/{escaped_key}")
        return

    if isinstance(value, list):
        for entry_index, entry in enumerate(value):
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                entry_segment = f"@id={_escape_path_segment(entry['id'])}"
            else:
                entry_segment = str(entry_index)
            yield from _iter_scalar_paths(entry, f"{current_path}/{entry_segment}")
        return

    yield current_path or "/"


def _iter_identical_localized_paths(value: object, current_path: str = "") -> Iterator[str]:
    """Находит локализованные блоки, где перевод не был подтверждён."""

    if isinstance(value, dict):
        russian_value = value.get("ru")
        english_value = value.get("en")
        if (
            isinstance(russian_value, str)
            and isinstance(english_value, str)
            and russian_value.strip()
            and russian_value.strip() == english_value.strip()
            and any(character.isalpha() for character in russian_value)
        ):
            yield current_path or "/"
        for key in sorted(value):
            escaped_key = _escape_path_segment(str(key))
            yield from _iter_identical_localized_paths(value[key], f"{current_path}/{escaped_key}")
        return

    if isinstance(value, list):
        for entry_index, entry in enumerate(value):
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                entry_segment = f"@id={_escape_path_segment(entry['id'])}"
            else:
                entry_segment = str(entry_index)
            yield from _iter_identical_localized_paths(entry, f"{current_path}/{entry_segment}")


def _has_localized_value(value: object) -> bool:
    """Проверяет наличие непустого и не placeholder локализованного текста."""

    if not isinstance(value, dict):
        return False
    localized_values = [entry for entry in value.values() if isinstance(entry, str) and entry.strip()]
    return any(not _is_placeholder(entry) for entry in localized_values)


def _has_nonempty_list(value: object) -> bool:
    """Проверяет, что значение является непустым списком."""

    return isinstance(value, list) and bool(value)


def _has_nested_nonempty_list(candidate_payload: dict[str, object], block_name: str, field_name: str) -> bool:
    """Проверяет вложенный список без небезопасных приведений типов."""

    block_value = candidate_payload.get(block_name)
    return isinstance(block_value, dict) and _has_nonempty_list(block_value.get(field_name))


def _is_placeholder(value: str) -> bool:
    """Определяет служебный fallback, который нельзя считать распознанным значением."""

    normalized_value = value.casefold()
    return any(marker in normalized_value for marker in _PLACEHOLDER_MARKERS)


def _build_list_entry_path(section_name: str, entry: dict[object, object], entry_index: int) -> str:
    """Строит стабильный путь к записи по id или безопасному индексу."""

    entry_id = entry.get("id")
    if isinstance(entry_id, str) and entry_id:
        return f"/{section_name}/@id={_escape_path_segment(entry_id)}"
    return f"/{section_name}/{entry_index}"


def _escape_path_segment(segment: str) -> str:
    """Экранирует сегмент по правилам JSON Pointer."""

    return segment.replace("~", "~0").replace("/", "~1")


def _sanitize_source_file_name(source_file_name: str) -> str:
    """Удаляет каталоги из недоверенного имени upload-файла."""

    normalized_file_name = source_file_name.replace("\\", "/")
    safe_file_name = Path(normalized_file_name).name
    return safe_file_name if safe_file_name not in {"", ".", ".."} else "resume"
