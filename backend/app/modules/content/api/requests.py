"""Request-модели mutation-path контентной админки."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DraftSnapshotUpsertRequest(BaseModel):
    """Тело запроса на сохранение текущего draft snapshot."""

    payload: dict[str, Any]


class SnapshotRollbackRequest(BaseModel):
    """Тело безопасного rollback с optimistic concurrency для draft."""

    model_config = ConfigDict(populate_by_name=True)

    expected_draft_checksum_sha256: str = Field(
        alias="expectedDraftChecksumSha256",
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-fA-F]{64}$",
    )
