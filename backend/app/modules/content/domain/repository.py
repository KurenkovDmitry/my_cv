"""Контракты репозиториев snapshot-модуля контента."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from app.modules.content.domain.entities import (
    PortfolioSnapshotRecord,
    PortfolioSnapshotRevisionRecord,
    SnapshotRevisionContext,
)


class ContentSnapshotNotFoundError(LookupError):
    """Сигнализирует, что в основном источнике пока нет нужного snapshot."""

    code = "CONTENT_SNAPSHOT_NOT_FOUND"


class ContentSnapshotRevisionNotFoundError(LookupError):
    """Сигнализирует, что выбранная неизменяемая версия snapshot не найдена."""

    code = "CONTENT_SNAPSHOT_REVISION_NOT_FOUND"


class ContentSnapshotConcurrentWriteError(RuntimeError):
    """Сигнализирует об изменении current snapshot между review и записью."""

    code = "CONTENT_SNAPSHOT_CONCURRENT_WRITE"

    def __init__(self, *, expected_checksum: str, actual_checksum: str) -> None:
        super().__init__("Current snapshot was changed by another operation.")
        self.expected_checksum = expected_checksum
        self.actual_checksum = actual_checksum


class ContentRepository(Protocol):
    """Описывает минимальный контракт чтения контентного snapshot для SSR и админки."""

    async def get_snapshot(self, snapshot_kind: str) -> PortfolioSnapshotRecord:
        """Возвращает snapshot нужного типа из выбранного источника данных."""


class ContentMutationRepository(Protocol):
    """Контракт mutation-path для сохранения draft и публикации snapshot."""

    async def get_snapshot(self, snapshot_kind: str) -> PortfolioSnapshotRecord:
        """Возвращает snapshot нужного типа для дальнейшей мутации."""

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
        """Сохраняет актуальный snapshot и его неизменяемую историческую версию."""

    async def list_snapshot_revisions(
        self,
        *,
        snapshot_kind: str | None,
        limit: int,
        before_revision_sequence: int | None,
    ) -> list[PortfolioSnapshotRevisionRecord]:
        """Возвращает страницу версий в обратном хронологическом порядке."""

    async def get_snapshot_revision(
        self,
        revision_id: str,
    ) -> PortfolioSnapshotRevisionRecord:
        """Возвращает выбранную версию вместе с payload для rollback."""

    async def is_asset_referenced_by_revision(self, asset_id: str) -> bool:
        """Проверяет, нужен ли asset хотя бы одной сохранённой версии."""


class ContentAdminRepository(ContentRepository, ContentMutationRepository, Protocol):
    """Объединённый контракт read+write для административного управления snapshot."""
