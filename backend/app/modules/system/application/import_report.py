"""Нормализация Import Report на доверительной границе backend."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

IMPORT_REPORT_VERSION = "portfolio.import.report.v1"
_MAX_REPORT_ITEMS = 5000
_MAX_TEXT_LENGTH = 1000
_KNOWN_REPORT_LIST_FIELDS = (
    "missingFields",
    "conflicts",
    "provenance",
    "warnings",
    "validationErrors",
)


def build_portfolio_document_import_report(
    candidate_payload: dict[str, object],
    *,
    source_file_name: str,
    source_type: str,
    source_digest_sha256: str,
) -> dict[str, object]:
    """Строит совместимый report для raw JSON и старых версий importer-а.

    Backend не пытается повторить эвристики CV parser-а. Для уже
    структурированного portfolio-документа provenance указывает сам документ,
    а confidence равен единице. Структурные ошибки фиксируются в отчёте и могут
    запретить полную замену draft на уровне application-сервиса.
    """

    safe_source_file_name = sanitize_source_file_name(source_file_name)
    field_paths = list(_iter_scalar_paths(candidate_payload))[:_MAX_REPORT_ITEMS]
    field_confidence = [
        {
            "path": field_path,
            "score": 1.0,
            "basis": "validated_portfolio_document",
        }
        for field_path in field_paths
    ]
    provenance = [
        {
            "path": field_path,
            "sourceKind": "source_document",
            "sourceSection": _read_top_level_section(field_path),
            "sourceReference": (
                f"{safe_source_file_name}#{_read_top_level_section(field_path)}"
            ),
        }
        for field_path in field_paths
    ]
    validation_errors = _validate_portfolio_payload(candidate_payload)
    warnings = []
    if candidate_payload.get("needsManualReview") is True:
        warnings.append(
            {
                "code": "MANUAL_REVIEW_REQUIRED",
                "message": "Candidate must be reviewed before it can replace draft fields.",
            },
        )

    return {
        "reportVersion": IMPORT_REPORT_VERSION,
        "reportId": str(uuid4()),
        "source": {
            "fileName": safe_source_file_name,
            "format": source_type,
            "digestSha256": source_digest_sha256,
            "protectedReference": f"import-source:sha256:{source_digest_sha256}",
        },
        "baseVersion": None,
        "detectedLayout": "portfolio_document",
        "detectedSections": _detect_portfolio_sections(candidate_payload),
        "foundSections": _detect_portfolio_sections(candidate_payload),
        "missingFields": _find_basic_missing_fields(candidate_payload),
        "conflicts": [],
        "confidence": {
            "overall": 1.0 if field_paths else 0.0,
            "fields": field_confidence,
        },
        "provenance": provenance,
        "warnings": warnings,
        "validationErrors": validation_errors,
        "comparisons": [],
    }


def normalize_import_report(
    report_payload: object,
    *,
    candidate_payload: dict[str, object],
    source_file_name: str,
    source_type: str,
    source_digest_sha256: str,
) -> dict[str, object]:
    """Проверяет внешний report и дополняет отсутствующие поля fallback-данными.

    Имя и формат источника всегда берутся из фактически загруженного файла, а
    не из subprocess output. Строки и массивы ограничиваются, чтобы повреждённый
    или подменённый report не мог раздувать JSON в БД/API.
    """

    fallback_report = build_portfolio_document_import_report(
        candidate_payload,
        source_file_name=source_file_name,
        source_type=source_type,
        source_digest_sha256=source_digest_sha256,
    )
    if not isinstance(report_payload, dict):
        return fallback_report

    normalized_report: dict[str, object] = {
        "reportVersion": IMPORT_REPORT_VERSION,
        "reportId": _normalize_text(
            report_payload.get("reportId"),
            fallback=str(fallback_report["reportId"]),
        ),
        "source": fallback_report["source"],
        "baseVersion": _normalize_optional_text(report_payload.get("baseVersion")),
        "detectedLayout": _normalize_text(
            report_payload.get("detectedLayout"),
            fallback=str(fallback_report["detectedLayout"]),
        ),
        "detectedSections": _normalize_string_list(
            report_payload.get("detectedSections"),
        ),
        "foundSections": _normalize_string_list(
            report_payload.get("foundSections", report_payload.get("detectedSections")),
        ),
    }
    for report_field_name in _KNOWN_REPORT_LIST_FIELDS:
        normalized_report[report_field_name] = _normalize_report_item_list(
            report_payload.get(report_field_name),
            fallback=fallback_report[report_field_name],
        )

    normalized_report["confidence"] = _normalize_confidence(
        report_payload.get("confidence"),
        fallback=fallback_report["confidence"],
    )
    normalized_report["comparisons"] = _normalize_comparison_list(
        report_payload.get("comparisons"),
    )
    return normalized_report


def summarize_import_report(import_report: dict[str, object]) -> dict[str, object]:
    """Возвращает компактную сводку для registry и списка кандидатов."""

    confidence = import_report.get("confidence")
    overall_confidence = confidence.get("overall") if isinstance(confidence, dict) else 0.0
    return {
        "reportVersion": import_report.get("reportVersion", IMPORT_REPORT_VERSION),
        "reportId": import_report.get("reportId"),
        "baseVersion": import_report.get("baseVersion"),
        "missingFieldsCount": _count_list(import_report.get("missingFields")),
        "conflictsCount": _count_list(import_report.get("conflicts")),
        "warningsCount": _count_list(import_report.get("warnings")),
        "validationErrorsCount": _count_list(import_report.get("validationErrors")),
        "confidenceOverall": overall_confidence if isinstance(overall_confidence, (int, float)) else 0.0,
    }


def read_import_report_from_candidate_document(
    candidate_document: dict[str, object],
    *,
    candidate_payload: dict[str, object],
    source_file_name: str,
    source_type: str,
    source_digest_sha256: str,
) -> dict[str, object]:
    """Извлекает полный report из file-backed candidate с fallback для v1."""

    return normalize_import_report(
        candidate_document.get("importReport"),
        candidate_payload=candidate_payload,
        source_file_name=source_file_name,
        source_type=source_type,
        source_digest_sha256=source_digest_sha256,
    )


def attach_import_review(
    import_report: dict[str, object],
    *,
    base_version: str,
    review_fields: list[dict[str, object]],
) -> dict[str, object]:
    """Добавляет current/imported сравнения с безопасным решением по умолчанию.

    Отчёт остаётся защищённым admin-документом: значения не попадают в audit и
    обычные application logs. Для каждого изменения начальное решение —
    `keep_current`, поэтому само создание report не меняет draft.
    """

    confidence_by_path = _index_confidence_by_path(import_report.get("confidence"))
    provenance_by_path = _index_provenance_by_path(import_report.get("provenance"))
    fallback_confidence = _read_overall_confidence(import_report.get("confidence"))
    fallback_source_reference = _read_protected_source_reference(import_report.get("source"))
    comparisons: list[dict[str, object]] = []
    for review_field in review_fields[:_MAX_REPORT_ITEMS]:
        field_path = review_field.get("path")
        if not isinstance(field_path, str):
            continue
        comparison = {
            "path": field_path,
            "changeKind": review_field.get("changeKind", "changed"),
            "current": review_field.get("currentValue"),
            "imported": review_field.get("candidateValue"),
            "decision": "keep_current",
            "status": "pending",
            "confidence": confidence_by_path.get(field_path, fallback_confidence),
        }
        provenance = provenance_by_path.get(field_path)
        comparison["provenance"] = provenance or {
            "sourceKind": "source_document",
            "sourceSection": _read_top_level_section(field_path),
            "sourceReference": fallback_source_reference,
        }
        comparisons.append(comparison)

    enriched_report = dict(import_report)
    enriched_report["baseVersion"] = base_version
    enriched_report["comparisons"] = comparisons
    return enriched_report


def apply_import_report_decisions(
    import_report: dict[str, object],
    *,
    decisions_by_path: dict[str, str],
    resolved_values_by_path: dict[str, object] | None = None,
    operation_status: str,
) -> dict[str, object]:
    """Фиксирует решения review без добавления значений в audit metadata."""

    existing_comparisons = import_report.get("comparisons")
    if not isinstance(existing_comparisons, list):
        return import_report
    updated_comparisons: list[dict[str, object]] = []
    for comparison in existing_comparisons:
        if not isinstance(comparison, dict):
            continue
        field_path = comparison.get("path")
        selected_decision = decisions_by_path.get(field_path) if isinstance(field_path, str) else None
        updated_comparison = dict(comparison)
        if selected_decision is not None:
            updated_comparison["decision"] = selected_decision
            if selected_decision == "skip":
                updated_comparison["status"] = "pending"
            elif selected_decision == "keep_current":
                updated_comparison["status"] = "resolved"
            else:
                updated_comparison["status"] = operation_status
            if (
                selected_decision in {"merge", "replace"}
                and resolved_values_by_path is not None
                and field_path in resolved_values_by_path
            ):
                updated_comparison["applied"] = resolved_values_by_path[field_path]
        updated_comparisons.append(updated_comparison)
    updated_report = dict(import_report)
    updated_report["comparisons"] = updated_comparisons
    return updated_report


def sanitize_source_file_name(source_file_name: str) -> str:
    """Оставляет только безопасную basename-часть имени upload-файла."""

    normalized_file_name = source_file_name.replace("\\", "/")
    safe_file_name = Path(normalized_file_name).name
    return safe_file_name if safe_file_name not in {"", ".", ".."} else "resume"


def _normalize_report_item_list(value: object, *, fallback: object) -> list[dict[str, object]]:
    """Нормализует массив issue/provenance записей внешнего report."""

    source_items = value if isinstance(value, list) else fallback
    if not isinstance(source_items, list):
        return []
    normalized_items: list[dict[str, object]] = []
    for item in source_items[:_MAX_REPORT_ITEMS]:
        if not isinstance(item, dict):
            continue
        normalized_item: dict[str, object] = {}
        for key, item_value in item.items():
            if key == "details" and isinstance(item_value, dict):
                normalized_item[key] = _normalize_details(item_value)
            elif isinstance(item_value, str):
                normalized_item[str(key)] = item_value[:_MAX_TEXT_LENGTH]
            elif isinstance(item_value, (bool, int, float)) or item_value is None:
                normalized_item[str(key)] = item_value
        if normalized_item:
            normalized_items.append(normalized_item)
    return normalized_items


def _normalize_confidence(value: object, *, fallback: object) -> dict[str, object]:
    """Проверяет диапазон overall и field confidence."""

    fallback_confidence = fallback if isinstance(fallback, dict) else {"overall": 0.0, "fields": []}
    confidence_payload = value if isinstance(value, dict) else fallback_confidence
    overall_value = confidence_payload.get("overall")
    overall_score = _clamp_score(overall_value)
    field_entries = _normalize_report_item_list(
        confidence_payload.get("fields"),
        fallback=fallback_confidence.get("fields", []),
    )
    normalized_fields = []
    for field_entry in field_entries:
        field_path = field_entry.get("path")
        if not isinstance(field_path, str) or not field_path.startswith("/"):
            continue
        normalized_fields.append(
            {
                "path": field_path,
                "score": _clamp_score(field_entry.get("score")),
                "basis": _normalize_text(field_entry.get("basis"), fallback="unspecified"),
            },
        )
    return {
        "overall": overall_score,
        "fields": normalized_fields,
    }


def _normalize_details(details: dict[object, object]) -> dict[str, object]:
    """Оставляет в details только компактные JSON-скаляры."""

    normalized_details: dict[str, object] = {}
    for key, value in list(details.items())[:50]:
        if isinstance(value, str):
            normalized_details[str(key)] = value[:_MAX_TEXT_LENGTH]
        elif isinstance(value, (bool, int, float)) or value is None:
            normalized_details[str(key)] = value
    return normalized_details


def _normalize_string_list(value: object) -> list[str]:
    """Нормализует строковой список с ограничением размера."""

    if not isinstance(value, list):
        return []
    return [entry[:_MAX_TEXT_LENGTH] for entry in value[:_MAX_REPORT_ITEMS] if isinstance(entry, str)]


def _normalize_text(value: object, *, fallback: str) -> str:
    """Возвращает ограниченную строку или безопасный fallback."""

    return value[:_MAX_TEXT_LENGTH] if isinstance(value, str) and value else fallback


def _normalize_optional_text(value: object) -> str | None:
    """Нормализует nullable идентификатор версии."""

    return value[:_MAX_TEXT_LENGTH] if isinstance(value, str) and value else None


def _normalize_comparison_list(value: object) -> list[dict[str, object]]:
    """Оставляет только поддерживаемые поля защищённых сравнений."""

    if not isinstance(value, list):
        return []
    normalized_comparisons: list[dict[str, object]] = []
    for comparison in value[:_MAX_REPORT_ITEMS]:
        if not isinstance(comparison, dict):
            continue
        field_path = comparison.get("path")
        if not isinstance(field_path, str) or not field_path.startswith("/"):
            continue
        normalized_comparison = {
            "path": field_path[:_MAX_TEXT_LENGTH],
            "changeKind": _normalize_text(comparison.get("changeKind"), fallback="changed"),
            "current": comparison.get("current"),
            "imported": comparison.get("imported"),
            "decision": _normalize_text(comparison.get("decision"), fallback="keep_current"),
            "status": _normalize_text(comparison.get("status"), fallback="pending"),
            "confidence": _clamp_score(comparison.get("confidence")),
        }
        if "applied" in comparison:
            normalized_comparison["applied"] = comparison.get("applied")
        provenance = comparison.get("provenance")
        if isinstance(provenance, dict):
            normalized_comparison["provenance"] = _normalize_details(provenance)
        normalized_comparisons.append(normalized_comparison)
    return normalized_comparisons


def _index_confidence_by_path(value: object) -> dict[str, float]:
    """Индексирует field confidence для обогащения diff без квадратичного поиска."""

    if not isinstance(value, dict) or not isinstance(value.get("fields"), list):
        return {}
    confidence_index: dict[str, float] = {}
    for field_entry in value["fields"]:
        if not isinstance(field_entry, dict):
            continue
        field_path = field_entry.get("path")
        if isinstance(field_path, str):
            confidence_index[field_path] = _clamp_score(field_entry.get("score"))
    return confidence_index


def _index_provenance_by_path(value: object) -> dict[str, dict[str, object]]:
    """Индексирует provenance для присоединения к изменённым полям."""

    if not isinstance(value, list):
        return {}
    provenance_index: dict[str, dict[str, object]] = {}
    for provenance_entry in value:
        if not isinstance(provenance_entry, dict):
            continue
        field_path = provenance_entry.get("path")
        if isinstance(field_path, str):
            provenance_index[field_path] = _normalize_details(provenance_entry)
    return provenance_index


def _read_overall_confidence(value: object) -> float:
    """Возвращает общий confidence как fallback для семантически выровненного пути."""

    if not isinstance(value, dict):
        return 0.0
    return _clamp_score(value.get("overall"))


def _read_protected_source_reference(value: object) -> str:
    """Возвращает opaque source reference для comparison provenance."""

    if not isinstance(value, dict):
        return "import-source:unavailable"
    protected_reference = value.get("protectedReference")
    return (
        protected_reference
        if isinstance(protected_reference, str)
        else "import-source:unavailable"
    )


def _clamp_score(value: object) -> float:
    """Ограничивает confidence диапазоном от нуля до единицы."""

    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return 0.0
    return round(min(max(float(value), 0.0), 1.0), 4)


def _validate_portfolio_payload(candidate_payload: dict[str, object]) -> list[dict[str, object]]:
    """Возвращает структурные ошибки готового portfolio-документа."""

    validation_errors: list[dict[str, object]] = []
    if candidate_payload.get("version") != "portfolio.v1":
        validation_errors.append(
            {
                "code": "INVALID_PORTFOLIO_VERSION",
                "message": "Candidate version must be 'portfolio.v1'.",
                "path": "/version",
            },
        )
    if not isinstance(candidate_payload.get("profile"), dict):
        validation_errors.append(
            {
                "code": "INVALID_PROFILE_BLOCK",
                "message": "Candidate profile must be an object.",
                "path": "/profile",
            },
        )
    return validation_errors


def _find_basic_missing_fields(candidate_payload: dict[str, object]) -> list[dict[str, object]]:
    """Отмечает ключевые поля, отсутствующие в готовом portfolio-документе."""

    missing_fields: list[dict[str, object]] = []
    profile = candidate_payload.get("profile")
    profile_payload = profile if isinstance(profile, dict) else {}
    for field_name in ("displayName", "headline"):
        field_value = profile_payload.get(field_name)
        if isinstance(field_value, dict) and any(
            isinstance(localized_value, str) and localized_value.strip()
            for localized_value in field_value.values()
        ):
            continue
        missing_fields.append(
            {
                "code": "MISSING_IMPORT_FIELD",
                "message": "The document does not contain a usable value for this field.",
                "path": f"/profile/{field_name}",
                "details": {"required": True},
            },
        )
    return missing_fields


def _detect_portfolio_sections(candidate_payload: dict[str, object]) -> list[str]:
    """Определяет присутствующие пользовательские секции portfolio."""

    return sorted(
        section_name
        for section_name in ("profile", "experience", "education", "projects", "skills")
        if section_name in candidate_payload
    )


def _iter_scalar_paths(value: object, current_path: str = "") -> Iterator[str]:
    """Обходит JSON-совместимый payload и возвращает пути скаляров."""

    if isinstance(value, dict):
        for key in sorted(value):
            yield from _iter_scalar_paths(value[key], f"{current_path}/{_escape_path_segment(str(key))}")
        return
    if isinstance(value, list):
        for entry_index, entry in enumerate(value):
            entry_segment = str(entry_index)
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                entry_segment = f"@id={_escape_path_segment(entry['id'])}"
            yield from _iter_scalar_paths(entry, f"{current_path}/{entry_segment}")
        return
    yield current_path or "/"


def _read_top_level_section(field_path: str) -> str:
    """Возвращает первый сегмент JSON-пути для provenance."""

    path_segments = [segment for segment in field_path.split("/") if segment]
    return path_segments[0] if path_segments else "document"


def _escape_path_segment(segment: str) -> str:
    """Экранирует один JSON Pointer сегмент."""

    return segment.replace("~", "~0").replace("/", "~1")


def _count_list(value: object) -> int:
    """Безопасно считает элементы диагностического списка."""

    return len(value) if isinstance(value, list) else 0
