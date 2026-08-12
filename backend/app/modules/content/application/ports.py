"""Application-порты административных сценариев истории контента."""

from __future__ import annotations

from typing import Protocol

from app.modules.content.domain.entities import (
    PortfolioSnapshotRecord,
    PortfolioSnapshotRevisionRecord,
)
from app.modules.system.domain.entities import BackupArtifactRecord


class ContentVersionHistoryApplication(Protocol):
    """Интерфейс чтения истории и безопасного rollback для FastAPI-слоя."""

    async def list_snapshot_revisions(
        self,
        *,
        snapshot_kind: str | None,
        limit: int,
        before_revision_sequence: int | None,
    ) -> list[PortfolioSnapshotRevisionRecord]:
        """Возвращает компактную страницу неизменяемых версий snapshot."""

    async def rollback_snapshot_revision_to_draft(
        self,
        *,
        revision_id: str,
        expected_draft_checksum_sha256: str,
        actor_login: str,
        request_id: str | None,
    ) -> tuple[
        PortfolioSnapshotRecord,
        PortfolioSnapshotRevisionRecord,
        BackupArtifactRecord | None,
    ]:
        """Восстанавливает выбранную версию как новый draft с backup и аудитом."""
