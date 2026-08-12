"""Unit-тесты защищённого Import Report backend-контура."""

from __future__ import annotations

import pytest
from app.modules.system.api.requests import ApplyImportCandidateRequest
from app.modules.system.application.admin_service import (
    _build_import_decisions,
    _filter_resume_review_fields_by_provenance,
    _summarize_import_decisions,
)
from app.modules.system.application.import_report import (
    apply_import_report_decisions,
    attach_import_review,
    build_portfolio_document_import_report,
    normalize_import_report,
    summarize_import_report,
)


def _build_payload() -> dict[str, object]:
    """Возвращает минимальный валидный portfolio fixture без персональных данных."""

    return {
        "version": "portfolio.v1",
        "draft": True,
        "profile": {
            "displayName": {"ru": "Имя", "en": "Name"},
            "headline": {"ru": "Роль", "en": "Role"},
        },
        "skills": {"focusAreas": ["Python"]},
    }


def test_build_report_tracks_every_scalar_without_copying_values_to_provenance() -> None:
    """Строит source digest и provenance только с путями, без текстов полей."""

    import_report = build_portfolio_document_import_report(
        _build_payload(),
        source_file_name="../../resume.json",
        source_type="portfolio_json",
        source_digest_sha256="a" * 64,
    )

    provenance_paths = {entry["path"] for entry in import_report["provenance"]}
    assert import_report["source"]["fileName"] == "resume.json"
    assert import_report["source"]["digestSha256"] == "a" * 64
    assert import_report["reportId"]
    assert "/profile/displayName/ru" in provenance_paths
    assert "Имя" not in str(import_report["provenance"])
    assert import_report["validationErrors"] == []


def test_normalize_report_overrides_untrusted_source_metadata() -> None:
    """Не принимает filename, format и digest из subprocess как истину."""

    normalized_report = normalize_import_report(
        {
            "reportId": "external-report-id",
            "source": {
                "fileName": "spoofed.pdf",
                "format": "resume_pdf",
                "digestSha256": "0" * 64,
            },
            "detectedLayout": "functional",
            "detectedSections": ["skills"],
            "missingFields": [],
            "conflicts": [],
            "confidence": {"overall": 0.7, "fields": []},
            "provenance": [],
            "warnings": [],
            "validationErrors": [],
            "comparisons": [],
        },
        candidate_payload=_build_payload(),
        source_file_name="resume.md",
        source_type="resume_markdown",
        source_digest_sha256="b" * 64,
    )

    assert normalized_report["reportId"] == "external-report-id"
    assert normalized_report["source"] == {
        "fileName": "resume.md",
        "format": "resume_markdown",
        "digestSha256": "b" * 64,
        "protectedReference": f"import-source:sha256:{'b' * 64}",
    }


def test_review_and_apply_record_safe_default_and_merge_decision() -> None:
    """Начинает с keep_current и фиксирует явное merge-решение после apply."""

    import_report = build_portfolio_document_import_report(
        _build_payload(),
        source_file_name="resume.json",
        source_type="portfolio_json",
        source_digest_sha256="c" * 64,
    )
    reviewed_report = attach_import_review(
        import_report,
        base_version="revision-1",
        review_fields=[
            {
                "path": "/skills/focusAreas",
                "changeKind": "changed",
                "currentValue": ["SQL"],
                "candidateValue": ["Python"],
            },
        ],
    )

    assert reviewed_report["baseVersion"] == "revision-1"
    assert reviewed_report["comparisons"][0]["decision"] == "keep_current"
    assert reviewed_report["comparisons"][0]["status"] == "pending"

    applied_report = apply_import_report_decisions(
        reviewed_report,
        decisions_by_path={"/skills/focusAreas": "merge"},
        operation_status="applied",
    )
    assert applied_report["comparisons"][0]["decision"] == "merge"
    assert applied_report["comparisons"][0]["status"] == "applied"
    assert summarize_import_report(applied_report)["baseVersion"] == "revision-1"


def test_apply_records_keep_current_and_skip_as_distinct_statuses() -> None:
    """Считает keep_current разрешённым, а skip оставляет неподтверждённым."""

    reviewed_report = {
        "comparisons": [
            {"path": "/profile/headline/ru", "decision": "keep_current", "status": "pending"},
            {"path": "/profile/headline/en", "decision": "keep_current", "status": "pending"},
        ],
    }

    applied_report = apply_import_report_decisions(
        reviewed_report,
        decisions_by_path={
            "/profile/headline/ru": "keep_current",
            "/profile/headline/en": "skip",
        },
        operation_status="applied",
    )

    comparisons_by_path = {
        comparison["path"]: comparison
        for comparison in applied_report["comparisons"]
    }
    assert comparisons_by_path["/profile/headline/ru"]["status"] == "resolved"
    assert comparisons_by_path["/profile/headline/en"]["status"] == "pending"
    assert comparisons_by_path["/profile/headline/en"]["decision"] == "skip"


def test_apply_preserves_status_of_comparisons_not_present_in_request() -> None:
    """Не превращает невыбранное pending-поле в resolved во время другого apply."""

    reviewed_report = {
        "comparisons": [
            {"path": "/profile/headline/ru", "decision": "keep_current", "status": "pending"},
            {"path": "/profile/headline/en", "decision": "skip", "status": "pending"},
        ],
    }

    applied_report = apply_import_report_decisions(
        reviewed_report,
        decisions_by_path={"/profile/headline/ru": "replace"},
        operation_status="applied",
    )

    comparisons_by_path = {
        comparison["path"]: comparison
        for comparison in applied_report["comparisons"]
    }
    assert comparisons_by_path["/profile/headline/ru"]["status"] == "applied"
    assert comparisons_by_path["/profile/headline/en"] == reviewed_report["comparisons"][1]


def test_resume_review_uses_source_provenance_and_handles_aligned_ids() -> None:
    """Отсекает defaults/removes, сохраняя source patch после semantic ID alignment."""

    review_fields = [
        {"path": "/profile/avatarAsset", "operation": "set"},
        {"path": "/profile/displayName/ru", "operation": "set"},
        {"path": "/profile/headline/ru", "operation": "set"},
        {"path": "/skills/groups/@id=current-id", "operation": "set"},
        {"path": "/experience/@id=current-only", "operation": "remove"},
    ]
    import_report = {
        "missingFields": [{"path": "/profile/displayName"}],
        "provenance": [
            {
                "path": "/profile/avatarAsset",
                "sourceKind": "importer_default",
            },
            {
                "path": "/profile/displayName/ru",
                "sourceKind": "source_document",
            },
            {
                "path": "/profile/headline/ru",
                "sourceKind": "source_document",
            },
            {
                "path": "/skills/groups/@id=candidate-id/title/ru",
                "sourceKind": "source_document",
            },
            {
                "path": "/skills/groups/@id=candidate-id/id",
                "sourceKind": "importer_derived",
            },
        ],
    }

    filtered_review = _filter_resume_review_fields_by_provenance(
        review_fields,
        import_report=import_report,
    )

    assert [review_field["path"] for review_field in filtered_review] == [
        "/profile/headline/ru",
        "/skills/groups/@id=current-id",
    ]


def test_field_decisions_are_validated_against_report_and_patches() -> None:
    """Фиксирует все явные решения, но требует patch только для replace и merge."""

    import_report = {
        "comparisons": [
            {"path": "/skills/focusAreas"},
            {"path": "/profile/headline/ru"},
        ],
    }

    decisions, resolved_values = _build_import_decisions(
        replace_mode="field_replace",
        fields=[
            {
                "path": "/skills/focusAreas",
                "operation": "merge",
                "value": ["Python"],
            },
        ],
        field_decisions=[
            {"path": "/skills/focusAreas", "decision": "merge"},
            {"path": "/profile/headline/ru", "decision": "skip"},
        ],
        applied_sections=[],
        import_report=import_report,
    )

    assert decisions == {
        "/skills/focusAreas": "merge",
        "/profile/headline/ru": "skip",
    }
    assert resolved_values == {}


def test_field_decision_outside_report_is_rejected() -> None:
    """Не принимает решение по пути, которого нет в защищённом Import Report."""

    with pytest.raises(ValueError, match="not present in the import report"):
        _build_import_decisions(
            replace_mode="field_replace",
            fields=[],
            field_decisions=[
                {"path": "/themes/color", "decision": "keep_current"},
            ],
            applied_sections=[],
            import_report={"comparisons": []},
        )


def test_apply_request_accepts_camel_case_field_decisions_contract() -> None:
    """Сохраняет явный camelCase-контракт frontend без изменения внутренних имён."""

    request_payload = ApplyImportCandidateRequest.model_validate(
        {
            "replaceMode": "field_replace",
            "fields": [
                {
                    "path": "/profile/headline/ru",
                    "operation": "set",
                    "value": "Новая роль",
                },
            ],
            "fieldDecisions": [
                {"path": "/profile/headline/ru", "decision": "replace"},
                {"path": "/profile/headline/en", "decision": "keep_current"},
            ],
        },
    )

    assert [decision.decision for decision in request_payload.field_decisions] == [
        "replace",
        "keep_current",
    ]


def test_audit_decision_summary_contains_no_field_paths() -> None:
    """Пишет в audit только агрегаты решений без потенциально чувствительных ID из путей."""

    decision_summary = _summarize_import_decisions(
        {
            "/experience/@id=private-company/role/ru": "replace",
            "/profile/contacts/@id=private-email": "keep_current",
            "/projects/@id=closed-project/title/ru": "replace",
            "/skills/focusAreas": "skip",
        },
    )

    assert decision_summary == {"keep_current": 1, "replace": 2, "skip": 1}
    assert "private-company" not in str(decision_summary)


def test_invalid_portfolio_is_reported_as_validation_error() -> None:
    """Сохраняет validation error, который application gate затем блокирует."""

    import_report = build_portfolio_document_import_report(
        {"version": "unknown"},
        source_file_name="invalid.json",
        source_type="portfolio_json",
        source_digest_sha256="d" * 64,
    )

    validation_codes = {entry["code"] for entry in import_report["validationErrors"]}
    assert "INVALID_PORTFOLIO_VERSION" in validation_codes
    assert "INVALID_PROFILE_BLOCK" in validation_codes
