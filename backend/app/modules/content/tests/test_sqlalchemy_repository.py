"""Unit-тесты SQLAlchemy-репозитория контентного snapshot-модуля."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.database.models.public_models import PortfolioSnapshotRevision
from app.modules.content.domain.entities import SnapshotRevisionAction, SnapshotRevisionContext
from app.modules.content.domain.repository import ContentSnapshotNotFoundError
from app.modules.content.infrastructure.preview_repository import InMemoryContentRepository
from app.modules.content.infrastructure.sqlalchemy_repository import (
    FallbackContentRepository,
    SqlAlchemyContentRepository,
)


class FakeScalarResult:
    """Минимальная заглушка результата SQLAlchemy execute для unit-тестов без реальной БД."""

    def __init__(self, model: object | None) -> None:
        self._model = model

    def scalar_one_or_none(self) -> object | None:
        """Возвращает заранее подготовленную ORM-подобную модель."""

        return self._model

    def scalars(self) -> "FakeScalarCollection":
        """Возвращает коллекцию моделей для list-query истории."""

        models = self._model if isinstance(self._model, list) else [self._model]
        return FakeScalarCollection([model for model in models if model is not None])


class FakeScalarCollection:
    """Минимальная коллекция результата SQLAlchemy scalars()."""

    def __init__(self, models: list[object]) -> None:
        self._models = models

    def all(self) -> list[object]:
        """Возвращает все заранее подготовленные ORM-подобные модели."""

        return self._models


class FakeAsyncSession:
    """Подменяет AsyncSession и возвращает детерминированный результат execute."""

    def __init__(self, model: object | None) -> None:
        self._model = model

    async def execute(self, statement: object) -> FakeScalarResult:
        """Игнорирует SQL-выражение и возвращает подготовленную модель."""

        return FakeScalarResult(model=self._model)


class FakeMutationSession(FakeAsyncSession):
    """Имитирует flush/refresh, чтобы проверить атомарную append-логику репозитория."""

    def __init__(self, model: object) -> None:
        super().__init__(model=model)
        self.added_model: object | None = None

    def add(self, model: object) -> None:
        """Запоминает добавляемую immutable revision."""

        self.added_model = model

    async def flush(self) -> None:
        """Назначает значения, которые в PostgreSQL создают UUID/IDENTITY/default."""

        if isinstance(self.added_model, PortfolioSnapshotRevision):
            self.added_model.revision_id = UUID("cad20eb9-2252-450c-87c2-6de47792eecd")
            self.added_model.revision_sequence = 21
            self.added_model.created_at = datetime(2026, 8, 12, 9, 0, tzinfo=UTC)

    async def refresh(self, model: object) -> None:
        """Не меняет ORM-подобный объект: все server defaults заданы в flush."""


class MissingPrimaryRepository:
    """Имитирует пустой основной источник данных до первичного наполнения БД."""

    async def get_snapshot(self, snapshot_kind: str):  # type: ignore[no-untyped-def]
        raise ContentSnapshotNotFoundError(f"Snapshot '{snapshot_kind}' is missing.")


@pytest.mark.asyncio
async def test_sqlalchemy_content_repository_maps_snapshot_model() -> None:
    """Проверяет, что SQLAlchemy-репозиторий нормализует ORM-модель в API-совместимую сущность."""

    fake_snapshot_model = SimpleNamespace(
        snapshot_kind="published",
        content_schema_version="portfolio.v1",
        content_checksum_sha256="checksum-value",
        updated_at=datetime(2026, 8, 3, 16, 5, tzinfo=UTC),
        created_at=datetime(2026, 8, 3, 16, 0, tzinfo=UTC),
        is_active=True,
        current_revision_id=None,
        content_json={"version": "portfolio.v1", "draft": False},
    )
    repository = SqlAlchemyContentRepository(database_session=FakeAsyncSession(model=fake_snapshot_model))  # type: ignore[arg-type]

    snapshot_record = await repository.get_snapshot(snapshot_kind="published")

    assert snapshot_record.snapshot_kind == "published"
    assert snapshot_record.content_schema_version == "portfolio.v1"
    assert snapshot_record.content_checksum_sha256 == "checksum-value"
    assert snapshot_record.updated_at == "2026-08-03T16:05:00Z"
    assert snapshot_record.payload == {"version": "portfolio.v1", "draft": False}


@pytest.mark.asyncio
async def test_fallback_content_repository_uses_preview_when_primary_is_empty() -> None:
    """Проверяет, что fallback-репозиторий не ломает SSR, если БД еще не наполнена."""

    repository = FallbackContentRepository(
        primary_repository=MissingPrimaryRepository(),  # type: ignore[arg-type]
        fallback_repository=InMemoryContentRepository(),
    )

    snapshot_record = await repository.get_snapshot(snapshot_kind="draft")

    assert snapshot_record.snapshot_kind == "draft"
    assert snapshot_record.content_schema_version == "portfolio.v1"
    assert snapshot_record.payload["draft"] is True


@pytest.mark.asyncio
async def test_sqlalchemy_content_repository_maps_version_history() -> None:
    """Проверяет отделение immutable ORM-revision от domain-сущности."""

    revision_id = "47c09ae2-797d-4574-b661-469a94b0a6f1"
    fake_revision_model = SimpleNamespace(
        revision_id=revision_id,
        revision_sequence=14,
        snapshot_kind="draft",
        content_schema_version="portfolio.v1",
        content_checksum_sha256="a" * 64,
        created_at=datetime(2026, 8, 12, 8, 30, tzinfo=UTC),
        created_by_actor="admin",
        source_action="rollback",
        source_revision_id=None,
        source_reference=None,
        content_json={"version": "portfolio.v1", "draft": True},
    )
    repository = SqlAlchemyContentRepository(
        database_session=FakeAsyncSession(model=[fake_revision_model]),  # type: ignore[arg-type]
    )

    revision_items = await repository.list_snapshot_revisions(
        snapshot_kind="draft",
        limit=20,
        before_revision_sequence=None,
    )

    assert len(revision_items) == 1
    assert revision_items[0].revision_id == revision_id
    assert revision_items[0].revision_sequence == 14
    assert revision_items[0].source_action == "rollback"
    assert revision_items[0].payload == {"version": "portfolio.v1", "draft": True}


@pytest.mark.asyncio
async def test_save_snapshot_appends_revision_and_links_current_snapshot() -> None:
    """Каждый mutation-path создаёт отдельную revision и обновляет current pointer."""

    current_snapshot_model = SimpleNamespace(
        snapshot_kind="draft",
        content_schema_version="portfolio.v1",
        content_checksum_sha256="a" * 64,
        published_locale_codes=[],
        published_at=None,
        updated_at=datetime(2026, 8, 12, 8, 55, tzinfo=UTC),
        created_at=datetime(2026, 8, 12, 8, 50, tzinfo=UTC),
        is_active=True,
        current_revision_id=None,
        content_json={"version": "portfolio.v1", "draft": True},
    )
    database_session = FakeMutationSession(model=current_snapshot_model)
    repository = SqlAlchemyContentRepository(database_session=database_session)  # type: ignore[arg-type]

    saved_snapshot = await repository.save_snapshot(
        snapshot_kind="draft",
        payload={"version": "portfolio.v1", "draft": True, "profileAssetId": "asset-1"},
        content_schema_version="portfolio.v1",
        content_checksum_sha256="b" * 64,
        published_locale_codes=["ru", "en"],
        is_active=True,
        published_at=None,
        revision_context=SnapshotRevisionContext(
            source_action=SnapshotRevisionAction.IMPORT_APPLY,
            created_by_actor="admin",
            request_id="request-import",
            source_reference="candidate-1",
            referenced_asset_ids=("asset-1",),
        ),
        expected_current_checksum_sha256="a" * 64,
    )

    assert isinstance(database_session.added_model, PortfolioSnapshotRevision)
    assert database_session.added_model.source_action == "import_apply"
    assert database_session.added_model.source_reference == "candidate-1"
    assert database_session.added_model.referenced_asset_ids == ["asset-1"]
    assert str(current_snapshot_model.current_revision_id) == "cad20eb9-2252-450c-87c2-6de47792eecd"
    assert saved_snapshot.revision_id == "cad20eb9-2252-450c-87c2-6de47792eecd"
