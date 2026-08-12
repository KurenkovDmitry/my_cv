"""Доменные сущности контентного snapshot-модуля."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


@dataclass(slots=True, frozen=True)
class PortfolioSnapshotRecord:
    """Текущий слепок портфолио для SSR и публичного API."""

    snapshot_kind: str
    content_schema_version: str
    content_checksum_sha256: str
    updated_at: str
    payload: dict[str, Any]
    revision_id: str | None = None


class SnapshotRevisionAction(StrEnum):
    """Допустимые причины появления новой версии контента."""

    DRAFT_SAVE = "draft_save"
    PUBLISH = "publish"
    IMPORT_APPLY = "import_apply"
    ROLLBACK = "rollback"


@dataclass(slots=True, frozen=True)
class SnapshotRevisionContext:
    """Описывает причину и автора создания неизменяемой версии snapshot.

    Контекст передаётся application-слоем в репозиторий вместе с сохраняемым
    snapshot. Благодаря этому актуальная запись и её историческая версия
    фиксируются одной транзакцией, а infrastructure-слой не угадывает смысл
    административной операции.
    """

    source_action: SnapshotRevisionAction
    created_by_actor: str
    request_id: str | None = None
    source_revision_id: str | None = None
    source_reference: str | None = None
    referenced_asset_ids: tuple[str, ...] = ()


@dataclass(slots=True, frozen=True)
class PortfolioSnapshotRevisionRecord:
    """Неизменяемая версия draft или published snapshot.

    Полный payload доступен application-слою для восстановления, но список
    версий в API отдаёт только компактные метаданные и не дублирует тяжёлый JSON.
    """

    revision_id: str
    revision_sequence: int
    snapshot_kind: str
    content_schema_version: str
    content_checksum_sha256: str
    created_at: str
    created_by_actor: str
    source_action: str
    source_revision_id: str | None
    source_reference: str | None
    payload: dict[str, Any]
