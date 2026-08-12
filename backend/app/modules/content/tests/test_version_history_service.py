"""Unit-тесты application-сценариев истории контента и rollback."""

from __future__ import annotations

from typing import Any

import pytest

from app.modules.content.application.admin_service import ContentAdminService
from app.modules.content.domain.entities import (
    PortfolioSnapshotRecord,
    PortfolioSnapshotRevisionRecord,
    SnapshotRevisionAction,
    SnapshotRevisionContext,
)
from app.modules.content.domain.schema_validation import ContentSchemaValidator
from app.modules.content.errors import (
    ContentSchemaValidationError,
    ContentSnapshotRollbackConflictError,
)
from app.modules.system.domain.entities import BackupArtifactRecord
from app.modules.system.domain.storage import StoredBundleDocument


class FakeDatabaseSession:
    """Фиксирует границы транзакции без подключения PostgreSQL."""

    def __init__(self) -> None:
        self.commit_count = 0
        self.rollback_count = 0

    async def commit(self) -> None:
        """Запоминает успешное завершение application-сценария."""

        self.commit_count += 1

    async def rollback(self) -> None:
        """Запоминает откат application-сценария."""

        self.rollback_count += 1


class FakeContentRepository:
    """Хранит текущий draft и immutable revision для unit-теста сервиса."""

    def __init__(
        self,
        *,
        current_draft: PortfolioSnapshotRecord,
        source_revision: PortfolioSnapshotRevisionRecord,
    ) -> None:
        self.current_draft = current_draft
        self.source_revision = source_revision
        self.saved_payload: dict[str, object] | None = None
        self.saved_revision_context: SnapshotRevisionContext | None = None

    async def get_snapshot(self, snapshot_kind: str) -> PortfolioSnapshotRecord:
        """Возвращает текущий draft; published в этом сценарии не требуется."""

        assert snapshot_kind == "draft"
        return self.current_draft

    async def get_snapshot_revision(
        self,
        revision_id: str,
    ) -> PortfolioSnapshotRevisionRecord:
        """Возвращает выбранную тестовую revision."""

        assert revision_id == self.source_revision.revision_id
        return self.source_revision

    async def list_snapshot_revisions(
        self,
        *,
        snapshot_kind: str | None,
        limit: int,
        before_revision_sequence: int | None,
    ) -> list[PortfolioSnapshotRevisionRecord]:
        """Возвращает одну версию и проверяет передачу параметров pagination."""

        assert snapshot_kind in {None, self.source_revision.snapshot_kind}
        assert limit > 0
        assert before_revision_sequence is None
        return [self.source_revision]

    async def save_snapshot(
        self,
        snapshot_kind: str,
        payload: dict[str, object],
        content_schema_version: str,
        content_checksum_sha256: str,
        published_locale_codes: list[str],
        *,
        is_active: bool,
        published_at: object | None,
        revision_context: SnapshotRevisionContext,
        expected_current_checksum_sha256: str | None = None,
    ) -> PortfolioSnapshotRecord:
        """Имитирует атомарное сохранение snapshot и revision."""

        assert snapshot_kind == "draft"
        assert is_active is True
        assert published_at is None
        assert expected_current_checksum_sha256 == self.current_draft.content_checksum_sha256
        self.saved_payload = payload
        self.saved_revision_context = revision_context
        return PortfolioSnapshotRecord(
            snapshot_kind="draft",
            content_schema_version=content_schema_version,
            content_checksum_sha256=content_checksum_sha256,
            updated_at="2026-08-12T10:05:00Z",
            payload=payload,
        )

    async def is_asset_referenced_by_revision(self, asset_id: str) -> bool:
        """В тестовом payload нет ссылок на asset-файлы."""

        return False


class FakeSystemRepository:
    """Фиксирует backup registry и audit-событие rollback."""

    def __init__(self) -> None:
        self.audit_entries: list[dict[str, Any]] = []
        self.current_backup_id: str | None = None

    async def create_backup_artifact(self, **arguments: Any) -> BackupArtifactRecord:
        """Возвращает зарегистрированный backup с детерминированным id."""

        return BackupArtifactRecord(
            backup_id="backup-before-rollback",
            backup_kind=str(arguments["backup_kind"]),
            snapshot_kind=str(arguments["snapshot_kind"]),
            file_name="before-rollback.bundle.json",
            storage_path=str(arguments["storage_path"]),
            checksum_sha256=str(arguments["checksum_sha256"]),
            content_schema_version=str(arguments["content_schema_version"]),
            file_size_bytes=int(arguments["file_size_bytes"]),
            created_at="2026-08-12T10:04:00Z",
            created_by_actor=str(arguments["created_by_actor"]),
        )

    async def update_current_backup_artifact(self, backup_id: str | None) -> None:
        """Запоминает последний backup singleton-state."""

        self.current_backup_id = backup_id

    async def append_audit_log(self, **arguments: Any) -> None:
        """Запоминает безопасный audit payload для последующих проверок."""

        self.audit_entries.append(arguments)


class FakeBackupStorage:
    """Имитирует file-backed backup storage без записи на диск."""

    def __init__(self) -> None:
        self.deleted_paths: list[str] = []

    async def write_bundle(self, **arguments: Any) -> StoredBundleDocument:
        """Возвращает метаданные виртуального bundle-файла."""

        assert arguments["snapshot_kind"] == "before_rollback"
        assert arguments["backup_kind"] == "pre_rollback_backup"
        return StoredBundleDocument(
            storage_disk="local",
            storage_path="before_rollback/before-rollback.bundle.json",
            file_name="before-rollback.bundle.json",
            file_size_bytes=512,
            checksum_sha256="c" * 64,
        )

    async def delete_bundle(self, storage_path: str) -> None:
        """Запоминает compensating cleanup при ошибке транзакции."""

        self.deleted_paths.append(storage_path)


class FakeAssetStorage:
    """Заглушка asset-фасада; тестовые payload не содержат asset id."""


class FakeContentSchemaValidator:
    """Фиксирует обязательную schema validation без привязки к jsonschema."""

    def __init__(self) -> None:
        self.validated_payloads: list[dict[str, object]] = []

    def validate(self, payload: dict[str, object]) -> None:
        """Запоминает payload, прошедший application validation gate."""

        self.validated_payloads.append(payload)


class RejectingContentSchemaValidator:
    """Имитирует историческую версию, не проходящую актуальную schema."""

    def validate(self, payload: dict[str, object]) -> None:
        """Останавливает rollback до появления file/database side effects."""

        raise ContentSchemaValidationError(
            path="/profile",
            validation_rule="required",
            message="A required field is missing.",
        )


def _build_service(
    content_schema_validator: ContentSchemaValidator | None = None,
) -> tuple[
    ContentAdminService,
    FakeDatabaseSession,
    FakeContentRepository,
    FakeSystemRepository,
    FakeBackupStorage,
]:
    """Собирает сервис и наблюдаемые fake-зависимости для rollback-тестов."""

    current_draft = PortfolioSnapshotRecord(
        snapshot_kind="draft",
        content_schema_version="portfolio.v1",
        content_checksum_sha256="a" * 64,
        updated_at="2026-08-12T10:00:00Z",
        payload={"version": "portfolio.v1", "draft": True, "profile": {"name": "Current"}},
    )
    source_revision = PortfolioSnapshotRevisionRecord(
        revision_id="47c09ae2-797d-4574-b661-469a94b0a6f1",
        revision_sequence=7,
        snapshot_kind="published",
        content_schema_version="portfolio.v1",
        content_checksum_sha256="b" * 64,
        created_at="2026-08-11T09:00:00Z",
        created_by_actor="admin",
        source_action="publish",
        source_revision_id=None,
        source_reference=None,
        payload={"version": "portfolio.v1", "draft": False, "profile": {"name": "Previous"}},
    )
    database_session = FakeDatabaseSession()
    content_repository = FakeContentRepository(
        current_draft=current_draft,
        source_revision=source_revision,
    )
    system_repository = FakeSystemRepository()
    backup_storage = FakeBackupStorage()
    service = ContentAdminService(
        database_session=database_session,  # type: ignore[arg-type]
        content_repository=content_repository,  # type: ignore[arg-type]
        system_repository=system_repository,  # type: ignore[arg-type]
        backup_storage=backup_storage,  # type: ignore[arg-type]
        asset_storage=FakeAssetStorage(),  # type: ignore[arg-type]
        content_schema_validator=(
            content_schema_validator or FakeContentSchemaValidator()
        ),
    )
    return service, database_session, content_repository, system_repository, backup_storage


@pytest.mark.asyncio
async def test_rollback_creates_backup_new_revision_and_audit_entry() -> None:
    """Rollback не меняет источник и фиксирует восстановление как новую версию."""

    service, database_session, content_repository, system_repository, backup_storage = (
        _build_service()
    )

    restored_snapshot, source_revision, created_backup = (
        await service.rollback_snapshot_revision_to_draft(
            revision_id=content_repository.source_revision.revision_id,
            expected_draft_checksum_sha256=content_repository.current_draft.content_checksum_sha256,
            actor_login="admin",
            request_id="request-rollback",
        )
    )

    assert source_revision.payload["draft"] is False
    assert restored_snapshot.payload["draft"] is True
    assert restored_snapshot.payload["profile"] == {"name": "Previous"}
    assert content_repository.saved_revision_context is not None
    assert (
        content_repository.saved_revision_context.source_action
        is SnapshotRevisionAction.ROLLBACK
    )
    assert (
        content_repository.saved_revision_context.source_revision_id
        == source_revision.revision_id
    )
    assert created_backup is not None
    assert created_backup.backup_id == "backup-before-rollback"
    assert system_repository.current_backup_id == created_backup.backup_id
    assert system_repository.audit_entries[0]["action_code"] == "rollback_snapshot_revision"
    assert database_session.commit_count == 1
    assert database_session.rollback_count == 0
    assert backup_storage.deleted_paths == []


@pytest.mark.asyncio
async def test_rollback_rejects_stale_draft_without_side_effects() -> None:
    """Устаревшая контрольная сумма не создаёт backup и не меняет draft."""

    service, database_session, content_repository, system_repository, backup_storage = (
        _build_service()
    )

    with pytest.raises(ContentSnapshotRollbackConflictError) as captured_error:
        await service.rollback_snapshot_revision_to_draft(
            revision_id=content_repository.source_revision.revision_id,
            expected_draft_checksum_sha256="f" * 64,
            actor_login="admin",
            request_id="request-stale",
        )

    assert (
        captured_error.value.actual_checksum
        == content_repository.current_draft.content_checksum_sha256
    )
    assert content_repository.saved_payload is None
    assert system_repository.current_backup_id is None
    assert system_repository.audit_entries == []
    assert database_session.commit_count == 0
    assert backup_storage.deleted_paths == []


@pytest.mark.asyncio
async def test_version_history_rejects_unbounded_page() -> None:
    """Application-слой не разрешает обойти HTTP-лимит истории."""

    service, _, _, _, _ = _build_service()

    with pytest.raises(ValueError, match="limit must be between"):
        await service.list_snapshot_revisions(
            snapshot_kind=None,
            limit=101,
            before_revision_sequence=None,
        )


@pytest.mark.asyncio
async def test_rollback_validates_schema_before_creating_backup() -> None:
    """Невалидная version не создаёт backup, audit или новую revision."""

    service, database_session, content_repository, system_repository, backup_storage = (
        _build_service(RejectingContentSchemaValidator())
    )

    with pytest.raises(ContentSchemaValidationError):
        await service.rollback_snapshot_revision_to_draft(
            revision_id=content_repository.source_revision.revision_id,
            expected_draft_checksum_sha256=(
                content_repository.current_draft.content_checksum_sha256
            ),
            actor_login="admin",
            request_id="request-invalid-version",
        )

    assert content_repository.saved_payload is None
    assert system_repository.current_backup_id is None
    assert system_repository.audit_entries == []
    assert database_session.commit_count == 0
    assert database_session.rollback_count == 0
    assert backup_storage.deleted_paths == []
