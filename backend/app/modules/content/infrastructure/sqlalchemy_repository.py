"""SQLAlchemy-репозитории snapshot-модуля контента."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.public_models import PortfolioSnapshot, PortfolioSnapshotRevision
from app.modules.content.domain.entities import (
    PortfolioSnapshotRecord,
    PortfolioSnapshotRevisionRecord,
    SnapshotRevisionContext,
)
from app.modules.content.domain.repository import (
    ContentRepository,
    ContentSnapshotConcurrentWriteError,
    ContentSnapshotNotFoundError,
    ContentSnapshotRevisionNotFoundError,
)


def _serialize_datetime(value: datetime) -> str:
    """Нормализует datetime в UTC ISO-формат, который стабильно понимают frontend и API-контракты."""

    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


class SqlAlchemyContentRepository:
    """Читает и изменяет published/draft snapshot через SQLAlchemy."""

    def __init__(self, database_session: AsyncSession) -> None:
        self._database_session = database_session

    async def get_snapshot(self, snapshot_kind: str) -> PortfolioSnapshotRecord:
        """Возвращает последний snapshot нужного типа из таблицы public.portfolio_snapshot."""

        normalized_snapshot_kind = "draft" if snapshot_kind == "draft" else "published"
        snapshot_select = (
            select(PortfolioSnapshot)
            .where(PortfolioSnapshot.snapshot_kind == normalized_snapshot_kind)
            .order_by(
                PortfolioSnapshot.is_active.desc(),
                PortfolioSnapshot.updated_at.desc(),
                PortfolioSnapshot.created_at.desc(),
            )
            .limit(1)
        )
        snapshot_result = await self._database_session.execute(snapshot_select)
        snapshot_model = snapshot_result.scalar_one_or_none()

        if snapshot_model is None:
            raise ContentSnapshotNotFoundError(
                f"Snapshot with kind '{normalized_snapshot_kind}' is not available in PostgreSQL.",
            )

        return self._map_snapshot_model(snapshot_model=snapshot_model)

    async def save_snapshot(
        self,
        snapshot_kind: str,
        payload: dict[str, object],
        content_schema_version: str,
        content_checksum_sha256: str,
        published_locale_codes: list[str],
        *,
        is_active: bool,
        published_at: datetime | None,
        revision_context: SnapshotRevisionContext,
        expected_current_checksum_sha256: str | None = None,
    ) -> PortfolioSnapshotRecord:
        """Обновляет текущий snapshot и добавляет его immutable revision без commit.

        Обе записи используют одну SQLAlchemy-сессию. Поэтому вызывающий
        application-сервис либо фиксирует их вместе, либо откатывает вместе с
        audit-записью и другими side effect текущего сценария.
        """

        normalized_snapshot_kind = "draft" if snapshot_kind == "draft" else "published"
        existing_snapshot_select = (
            select(PortfolioSnapshot)
            .where(PortfolioSnapshot.snapshot_kind == normalized_snapshot_kind)
            .with_for_update()
            .limit(1)
        )
        existing_snapshot_result = await self._database_session.execute(existing_snapshot_select)
        snapshot_model = existing_snapshot_result.scalar_one_or_none()

        if expected_current_checksum_sha256 is not None:
            actual_checksum = (
                snapshot_model.content_checksum_sha256
                if snapshot_model is not None
                else ""
            )
            if actual_checksum != expected_current_checksum_sha256:
                raise ContentSnapshotConcurrentWriteError(
                    expected_checksum=expected_current_checksum_sha256,
                    actual_checksum=actual_checksum,
                )

        if snapshot_model is None:
            snapshot_model = PortfolioSnapshot(
                snapshot_kind=normalized_snapshot_kind,
                content_schema_version=content_schema_version,
                content_json=payload,
                content_checksum_sha256=content_checksum_sha256,
                published_locale_codes=published_locale_codes,
                is_active=is_active,
                published_at=published_at,
            )
            self._database_session.add(snapshot_model)
        else:
            snapshot_model.content_schema_version = content_schema_version
            snapshot_model.content_json = payload
            snapshot_model.content_checksum_sha256 = content_checksum_sha256
            snapshot_model.published_locale_codes = published_locale_codes
            snapshot_model.is_active = is_active
            snapshot_model.published_at = published_at
            snapshot_model.updated_at = datetime.now(UTC)

        await self._database_session.flush()
        await self._database_session.refresh(snapshot_model)

        revision_model = PortfolioSnapshotRevision(
            snapshot_kind=normalized_snapshot_kind,
            content_schema_version=content_schema_version,
            content_json=deepcopy(payload),
            content_checksum_sha256=content_checksum_sha256,
            published_locale_codes=list(published_locale_codes),
            referenced_asset_ids=sorted(set(revision_context.referenced_asset_ids)),
            source_action=revision_context.source_action.value,
            source_revision_id=(
                UUID(revision_context.source_revision_id)
                if revision_context.source_revision_id is not None
                else None
            ),
            source_reference=revision_context.source_reference,
            created_by_actor=revision_context.created_by_actor,
            request_id=revision_context.request_id,
        )
        self._database_session.add(revision_model)
        await self._database_session.flush()
        await self._database_session.refresh(revision_model)
        snapshot_model.current_revision_id = revision_model.revision_id
        await self._database_session.flush()
        await self._database_session.refresh(snapshot_model)
        return self._map_snapshot_model(snapshot_model=snapshot_model)

    async def list_snapshot_revisions(
        self,
        *,
        snapshot_kind: str | None,
        limit: int,
        before_revision_sequence: int | None,
    ) -> list[PortfolioSnapshotRevisionRecord]:
        """Возвращает страницу исторических версий без изменения транзакции."""

        revision_select = select(PortfolioSnapshotRevision)
        if snapshot_kind is not None:
            revision_select = revision_select.where(
                PortfolioSnapshotRevision.snapshot_kind == snapshot_kind,
            )
        if before_revision_sequence is not None:
            revision_select = revision_select.where(
                PortfolioSnapshotRevision.revision_sequence < before_revision_sequence,
            )

        revision_select = revision_select.order_by(
            PortfolioSnapshotRevision.revision_sequence.desc(),
        ).limit(limit)
        revision_result = await self._database_session.execute(revision_select)
        return [
            self._map_revision_model(revision_model)
            for revision_model in revision_result.scalars().all()
        ]

    async def get_snapshot_revision(
        self,
        revision_id: str,
    ) -> PortfolioSnapshotRevisionRecord:
        """Возвращает выбранную immutable revision или доменную not-found ошибку."""

        try:
            normalized_revision_id = UUID(revision_id)
        except ValueError as error:
            raise ContentSnapshotRevisionNotFoundError(
                f"Snapshot revision '{revision_id}' was not found.",
            ) from error

        revision_select = (
            select(PortfolioSnapshotRevision)
            .where(PortfolioSnapshotRevision.revision_id == normalized_revision_id)
            .limit(1)
        )
        revision_result = await self._database_session.execute(revision_select)
        revision_model = revision_result.scalar_one_or_none()
        if revision_model is None:
            raise ContentSnapshotRevisionNotFoundError(
                f"Snapshot revision '{revision_id}' was not found.",
            )
        return self._map_revision_model(revision_model)

    async def is_asset_referenced_by_revision(self, asset_id: str) -> bool:
        """Проверяет JSONB-массив ссылок через индексируемый containment-запрос."""

        asset_reference_select = select(
            func.count(PortfolioSnapshotRevision.revision_id) > 0,
        ).where(PortfolioSnapshotRevision.referenced_asset_ids.contains([asset_id]))
        asset_reference_result = await self._database_session.execute(asset_reference_select)
        return bool(asset_reference_result.scalar_one())

    def _map_snapshot_model(self, snapshot_model: PortfolioSnapshot) -> PortfolioSnapshotRecord:
        """Преобразует ORM-модель в стабильную доменную сущность snapshot-модуля."""

        return PortfolioSnapshotRecord(
            snapshot_kind=snapshot_model.snapshot_kind,
            content_schema_version=snapshot_model.content_schema_version,
            content_checksum_sha256=snapshot_model.content_checksum_sha256,
            updated_at=_serialize_datetime(snapshot_model.updated_at),
            payload=dict(snapshot_model.content_json),
            revision_id=(
                str(snapshot_model.current_revision_id)
                if snapshot_model.current_revision_id is not None
                else None
            ),
        )

    def _map_revision_model(
        self,
        revision_model: PortfolioSnapshotRevision,
    ) -> PortfolioSnapshotRevisionRecord:
        """Отделяет ORM-представление неизменяемой версии от domain-слоя."""

        return PortfolioSnapshotRevisionRecord(
            revision_id=str(revision_model.revision_id),
            revision_sequence=revision_model.revision_sequence,
            snapshot_kind=revision_model.snapshot_kind,
            content_schema_version=revision_model.content_schema_version,
            content_checksum_sha256=revision_model.content_checksum_sha256,
            created_at=_serialize_datetime(revision_model.created_at),
            created_by_actor=revision_model.created_by_actor,
            source_action=revision_model.source_action,
            source_revision_id=(
                str(revision_model.source_revision_id)
                if revision_model.source_revision_id is not None
                else None
            ),
            source_reference=revision_model.source_reference,
            payload=dict(revision_model.content_json),
        )


class FallbackContentRepository:
    """Сначала читает PostgreSQL, а при пустой или недоступной БД аккуратно падает в preview-источник."""

    def __init__(
        self,
        primary_repository: ContentRepository,
        fallback_repository: ContentRepository,
    ) -> None:
        self._primary_repository = primary_repository
        self._fallback_repository = fallback_repository

    async def get_snapshot(self, snapshot_kind: str) -> PortfolioSnapshotRecord:
        """Пытается читать production-источник, но не ломает локальную разработку без поднятой БД."""

        try:
            return await self._primary_repository.get_snapshot(snapshot_kind=snapshot_kind)
        except (ContentSnapshotNotFoundError, SQLAlchemyError):
            return await self._fallback_repository.get_snapshot(snapshot_kind=snapshot_kind)
