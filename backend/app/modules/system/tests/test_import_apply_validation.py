"""Тесты порядка безопасного применения Import Report к draft."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.modules.content.domain.entities import PortfolioSnapshotRecord
from app.modules.content.errors import ContentSchemaValidationError
from app.modules.system.application.admin_service import SystemAdminService
from app.modules.system.application.import_report import build_portfolio_document_import_report
from app.modules.system.application.resume_import_converter import ResumeImportConversionResult
from app.modules.system.domain.entities import ImportCandidateRecord
from app.modules.system.domain.storage import StoredBundleDocument
from app.modules.system.errors import ImportCandidateBaseVersionMissingError


class _RejectingContentSchemaValidator:
    """Отклоняет итоговый snapshot и запоминает переданный payload для проверки порядка."""

    def __init__(self, *, error_path: str = "/profile/headline") -> None:
        self.received_payload: dict[str, object] | None = None
        self._error_path = error_path

    def validate(self, payload: dict[str, object]) -> None:
        """Имитирует ошибку актуальной JSON Schema до создания backup."""

        self.received_payload = payload
        raise ContentSchemaValidationError(
            path=self._error_path,
            validation_rule="required",
            message="Test schema rejection.",
        )


class _AcceptingContentSchemaValidator:
    """Запоминает payload и подтверждает schema для успешных apply-сценариев."""

    def __init__(self) -> None:
        self.received_payloads: list[dict[str, object]] = []

    def validate(self, payload: dict[str, object]) -> None:
        """Фиксирует переданный payload без ошибки валидации."""

        self.received_payloads.append(payload)


def _build_successful_field_apply_service(
    *,
    import_report: dict[str, object],
) -> tuple[SystemAdminService, SimpleNamespace, SimpleNamespace, SimpleNamespace, PortfolioSnapshotRecord]:
    """Собирает успешный field apply с наблюдаемыми DB/file side effects."""

    current_payload: dict[str, object] = {
        "version": "portfolio.v1",
        "draft": True,
        "profile": {"headline": {"ru": "Текущая роль", "en": "Current role"}},
    }
    candidate_payload: dict[str, object] = {
        "version": "portfolio.v1",
        "draft": True,
        "profile": {"headline": {"ru": "Новая роль", "en": "New role"}},
    }
    import_candidate = ImportCandidateRecord(
        import_candidate_id="candidate-1",
        parse_status="parsed",
        content_schema_version="portfolio.v1",
        storage_path="candidate-1.json",
        checksum_sha256="a" * 64,
        created_at="2026-08-12T00:00:00Z",
        created_by_actor="admin",
        review_summary={
            "replaceableSections": ["profile"],
            "canReplaceFully": False,
            "sourceType": "resume_pdf",
            "sourceFileName": "resume.pdf",
        },
        import_report=import_report,
    )
    current_snapshot = PortfolioSnapshotRecord(
        snapshot_kind="draft",
        content_schema_version="portfolio.v1",
        content_checksum_sha256="b" * 64,
        updated_at="2026-08-12T00:00:00Z",
        payload=current_payload,
        revision_id="revision-current",
    )
    saved_snapshot = PortfolioSnapshotRecord(
        snapshot_kind="draft",
        content_schema_version="portfolio.v1",
        content_checksum_sha256="c" * 64,
        updated_at="2026-08-12T00:01:00Z",
        payload=candidate_payload,
        revision_id="revision-next",
    )

    async def update_report(
        import_candidate_id: str,
        *,
        import_report: dict[str, object],
    ) -> ImportCandidateRecord:
        """Возвращает candidate с обновлённым report как repository adapter."""

        assert import_candidate_id == "candidate-1"
        return replace(import_candidate, import_report=import_report)

    content_repository = SimpleNamespace(
        get_snapshot=AsyncMock(return_value=current_snapshot),
        save_snapshot=AsyncMock(return_value=saved_snapshot),
    )
    system_repository = SimpleNamespace(
        get_import_candidate=AsyncMock(return_value=import_candidate),
        update_import_candidate_report=AsyncMock(side_effect=update_report),
        complete_import_review=AsyncMock(),
        append_audit_log=AsyncMock(),
        create_backup_artifact=AsyncMock(),
    )
    import_candidate_storage = SimpleNamespace(
        load_candidate_document=AsyncMock(
            return_value={"snapshot": {"payload": candidate_payload}, "assets": []},
        ),
    )
    database_session = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())
    service = SystemAdminService(
        database_session=database_session,
        content_repository=content_repository,
        system_repository=system_repository,
        backup_storage=SimpleNamespace(write_bundle=AsyncMock(), delete_bundle=AsyncMock()),
        import_candidate_storage=import_candidate_storage,
        resume_import_converter=SimpleNamespace(),
        asset_storage=SimpleNamespace(delete_asset=AsyncMock()),
        content_schema_validator=_AcceptingContentSchemaValidator(),
    )
    service._create_backup_from_snapshot_record = AsyncMock(return_value=None)  # type: ignore[method-assign]
    return service, database_session, content_repository, system_repository, current_snapshot


def _build_apply_service(
    *,
    source_type: str,
) -> tuple[
    SystemAdminService,
    _RejectingContentSchemaValidator,
    SimpleNamespace,
    SimpleNamespace,
    SimpleNamespace,
    dict[str, object],
]:
    """Собирает изолированный apply-сценарий без DB и файловых side effects."""

    current_payload: dict[str, object] = {
        "version": "portfolio.v1",
        "draft": True,
        "profile": {"headline": {"ru": "Текущая роль", "en": "Current role"}},
    }
    candidate_payload: dict[str, object] = {
        "version": "portfolio.v1",
        "draft": True,
        "profile": {"headline": {"ru": "Новая роль", "en": "New role"}},
    }
    import_report: dict[str, object] = {
        "baseVersion": "revision-current",
        "validationErrors": [],
        "comparisons": [
            {"path": "/profile/headline/ru"},
            {"path": "/profile/headline/en"},
        ],
    }
    import_candidate = ImportCandidateRecord(
        import_candidate_id="candidate-1",
        parse_status="parsed",
        content_schema_version="portfolio.v1",
        storage_path="candidate-1.json",
        checksum_sha256="a" * 64,
        created_at="2026-08-12T00:00:00Z",
        created_by_actor="admin",
        review_summary={
            "replaceableSections": ["profile"],
            "canReplaceFully": False,
            "sourceType": source_type,
            "sourceFileName": "resume.pdf" if source_type.startswith("resume_") else "portfolio.json",
        },
        import_report=import_report,
    )
    current_snapshot = PortfolioSnapshotRecord(
        snapshot_kind="draft",
        content_schema_version="portfolio.v1",
        content_checksum_sha256="b" * 64,
        updated_at="2026-08-12T00:00:00Z",
        payload=current_payload,
        revision_id="revision-current",
    )
    content_repository = SimpleNamespace(
        get_snapshot=AsyncMock(return_value=current_snapshot),
        save_snapshot=AsyncMock(),
    )
    system_repository = SimpleNamespace(
        get_import_candidate=AsyncMock(return_value=import_candidate),
        create_backup_artifact=AsyncMock(),
    )
    import_candidate_storage = SimpleNamespace(
        load_candidate_document=AsyncMock(
            return_value={"snapshot": {"payload": candidate_payload}, "assets": []},
        ),
    )
    backup_storage = SimpleNamespace(write_bundle=AsyncMock())
    content_schema_validator = _RejectingContentSchemaValidator()
    service = SystemAdminService(
        database_session=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        content_repository=content_repository,
        system_repository=system_repository,
        backup_storage=backup_storage,
        import_candidate_storage=import_candidate_storage,
        resume_import_converter=SimpleNamespace(),
        asset_storage=SimpleNamespace(),
        content_schema_validator=content_schema_validator,
    )
    return (
        service,
        content_schema_validator,
        backup_storage,
        system_repository,
        content_repository,
        candidate_payload,
    )


async def test_final_import_payload_is_schema_validated_before_backup() -> None:
    """Не создаёт backup и версию, если итог после partial replace не прошёл schema."""

    (
        service,
        content_schema_validator,
        backup_storage,
        system_repository,
        content_repository,
        candidate_payload,
    ) = _build_apply_service(source_type="portfolio_json")

    with pytest.raises(ContentSchemaValidationError):
        await service.apply_import_candidate_to_draft(
            import_candidate_id="candidate-1",
            replace_mode="partial_replace",
            sections=["profile"],
            fields=[],
            field_decisions=[],
            actor_login="admin",
            request_id="request-1",
        )

    assert content_schema_validator.received_payload is not None
    assert content_schema_validator.received_payload["profile"] == candidate_payload["profile"]
    backup_storage.write_bundle.assert_not_awaited()
    system_repository.create_backup_artifact.assert_not_awaited()
    content_repository.save_snapshot.assert_not_awaited()


async def test_resume_candidate_rejects_section_replace_before_side_effects() -> None:
    """Не позволяет template-default полям CV затереть целый profile текущего draft."""

    (
        service,
        content_schema_validator,
        backup_storage,
        system_repository,
        content_repository,
        _,
    ) = _build_apply_service(source_type="resume_pdf")

    with pytest.raises(ValueError, match="support only field_replace"):
        await service.apply_import_candidate_to_draft(
            import_candidate_id="candidate-1",
            replace_mode="partial_replace",
            sections=["profile"],
            fields=[],
            field_decisions=[],
            actor_login="admin",
            request_id="request-1",
        )

    assert content_schema_validator.received_payload is None
    backup_storage.write_bundle.assert_not_awaited()
    system_repository.create_backup_artifact.assert_not_awaited()
    content_repository.save_snapshot.assert_not_awaited()


async def test_create_candidate_stages_full_schema_error_in_import_report() -> None:
    """Сохраняет невалидный portfolio JSON для review, но помечает report и parseStatus invalid."""

    candidate_payload: dict[str, object] = {
        "version": "portfolio.v1",
        "draft": True,
        "needsManualReview": True,
        "profile": {"headline": {"ru": "Роль", "en": "Role"}},
    }
    converter = SimpleNamespace(
        convert_to_portfolio_payload=AsyncMock(
            return_value=ResumeImportConversionResult(
                payload=candidate_payload,
                source_type="portfolio_json",
                bundled_assets=[],
                import_report=build_portfolio_document_import_report(
                    candidate_payload,
                    source_file_name="portfolio.json",
                    source_type="portfolio_json",
                    source_digest_sha256="c" * 64,
                ),
            ),
        ),
    )
    current_snapshot = PortfolioSnapshotRecord(
        snapshot_kind="draft",
        content_schema_version="portfolio.v1",
        content_checksum_sha256="d" * 64,
        updated_at="2026-08-12T00:00:00Z",
        payload={
            "version": "portfolio.v1",
            "profile": {"headline": {"ru": "Старая роль", "en": "Old role"}},
        },
        revision_id="revision-current",
    )
    staged_candidate = ImportCandidateRecord(
        import_candidate_id="candidate-invalid",
        parse_status="invalid",
        content_schema_version="portfolio.v1",
        storage_path="candidate-invalid.json",
        checksum_sha256="e" * 64,
        created_at="2026-08-12T00:00:00Z",
        created_by_actor="admin",
        review_summary={},
    )
    system_repository = SimpleNamespace(
        create_import_candidate=AsyncMock(return_value=staged_candidate),
        mark_pending_import_candidate=AsyncMock(),
        append_audit_log=AsyncMock(),
    )
    import_candidate_storage = SimpleNamespace(
        write_candidate_document=AsyncMock(
            return_value=StoredBundleDocument(
                storage_disk="local",
                storage_path="candidate-invalid.json",
                file_name="candidate-invalid.json",
                file_size_bytes=100,
                checksum_sha256="e" * 64,
            ),
        ),
        delete_candidate_document=AsyncMock(),
    )
    database_session = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())
    content_schema_validator = _RejectingContentSchemaValidator(error_path="")
    service = SystemAdminService(
        database_session=database_session,
        content_repository=SimpleNamespace(get_snapshot=AsyncMock(return_value=current_snapshot)),
        system_repository=system_repository,
        backup_storage=SimpleNamespace(),
        import_candidate_storage=import_candidate_storage,
        resume_import_converter=converter,
        asset_storage=SimpleNamespace(),
        content_schema_validator=content_schema_validator,
    )

    result = await service.create_import_candidate(
        source_file_name="portfolio.json",
        document_bytes=b'{"version":"portfolio.v1"}',
        source_content_type="application/json",
        actor_login="admin",
        request_id="request-2",
    )

    create_call = system_repository.create_import_candidate.await_args
    stored_report = create_call.kwargs["import_report"]
    assert result is staged_candidate
    assert create_call.kwargs["parse_status"] == "invalid"
    assert stored_report["validationErrors"] == [
        {
            "code": "CONTENT_SCHEMA_VALIDATION_FAILED",
            "message": "Portfolio snapshot does not match its content schema.",
            "path": "",
            "details": {"validationRule": "required"},
        },
    ]
    assert "Test schema rejection" not in str(stored_report)
    database_session.commit.assert_awaited_once()


async def test_keep_and_skip_review_commit_does_not_create_snapshot_or_backup() -> None:
    """Сохраняет явные решения без content mutation, backup и новой revision."""

    import_report: dict[str, object] = {
        "reportId": "report-1",
        "baseVersion": "revision-current",
        "validationErrors": [],
        "comparisons": [
            {"path": "/profile/headline/ru", "decision": "keep_current", "status": "pending"},
            {"path": "/profile/headline/en", "decision": "keep_current", "status": "pending"},
        ],
    }
    service, database_session, content_repository, system_repository, current_snapshot = (
        _build_successful_field_apply_service(import_report=import_report)
    )

    result = await service.apply_import_candidate_to_draft(
        import_candidate_id="candidate-1",
        replace_mode="field_replace",
        sections=[],
        fields=[],
        field_decisions=[
            {"path": "/profile/headline/ru", "decision": "keep_current"},
            {"path": "/profile/headline/en", "decision": "skip"},
        ],
        actor_login="admin",
        request_id="request-review",
    )

    saved_snapshot, backup_record, updated_candidate, applied_sections, applied_fields, _ = result
    assert saved_snapshot is current_snapshot
    assert backup_record is None
    assert applied_sections == []
    assert applied_fields == []
    content_repository.save_snapshot.assert_not_awaited()
    service._create_backup_from_snapshot_record.assert_not_awaited()  # type: ignore[attr-defined]
    updated_report = updated_candidate.import_report
    assert updated_report is not None
    assert updated_report["baseVersion"] == "revision-current"
    assert updated_report["resultVersion"] == "revision-current"
    comparisons_by_path = {
        comparison["path"]: comparison
        for comparison in updated_report["comparisons"]
    }
    assert comparisons_by_path["/profile/headline/ru"]["status"] == "resolved"
    assert comparisons_by_path["/profile/headline/en"]["status"] == "pending"
    audit_call = system_repository.append_audit_log.await_args.kwargs
    assert audit_call["change_summary"]["fieldDecisionCounts"] == {
        "keep_current": 1,
        "skip": 1,
    }
    assert "/profile" not in str(audit_call)
    database_session.commit.assert_awaited_once()


async def test_content_apply_rebases_report_and_preserves_unselected_statuses() -> None:
    """Переносит baseVersion на новую revision, не меняя pending skip другого поля."""

    import_report: dict[str, object] = {
        "reportId": "report-1",
        "baseVersion": "revision-current",
        "validationErrors": [],
        "comparisons": [
            {"path": "/profile/headline/ru", "decision": "keep_current", "status": "pending"},
            {"path": "/profile/headline/en", "decision": "skip", "status": "pending"},
        ],
    }
    service, _, content_repository, system_repository, _ = (
        _build_successful_field_apply_service(import_report=import_report)
    )

    result = await service.apply_import_candidate_to_draft(
        import_candidate_id="candidate-1",
        replace_mode="field_replace",
        sections=[],
        fields=[
            {
                "path": "/profile/headline/ru",
                "operation": "set",
                "value": "Новая роль",
            },
        ],
        field_decisions=[
            {"path": "/profile/headline/ru", "decision": "replace"},
        ],
        actor_login="admin",
        request_id="request-apply",
    )

    updated_report = result[2].import_report
    assert updated_report is not None
    assert updated_report["baseVersion"] == "revision-next"
    assert updated_report["resultVersion"] == "revision-next"
    comparisons_by_path = {
        comparison["path"]: comparison
        for comparison in updated_report["comparisons"]
    }
    assert comparisons_by_path["/profile/headline/ru"]["status"] == "applied"
    assert comparisons_by_path["/profile/headline/en"] == import_report["comparisons"][1]
    content_repository.save_snapshot.assert_awaited_once()
    system_repository.update_import_candidate_report.assert_awaited_once()


@pytest.mark.parametrize(
    "import_report",
    [
        {"validationErrors": [], "comparisons": []},
        {"baseVersion": None, "validationErrors": [], "comparisons": []},
    ],
)
async def test_missing_import_base_version_fails_closed_without_side_effects(
    import_report: dict[str, object],
) -> None:
    """Legacy candidate без baseVersion требует повторной безопасной загрузки."""

    service, database_session, content_repository, system_repository, _ = (
        _build_successful_field_apply_service(import_report=import_report)
    )

    with pytest.raises(ImportCandidateBaseVersionMissingError, match="trusted base version"):
        await service.apply_import_candidate_to_draft(
            import_candidate_id="candidate-1",
            replace_mode="field_replace",
            sections=[],
            fields=[],
            field_decisions=[],
            actor_login="admin",
            request_id="request-legacy",
        )

    content_repository.save_snapshot.assert_not_awaited()
    system_repository.update_import_candidate_report.assert_not_awaited()
    database_session.commit.assert_not_awaited()
