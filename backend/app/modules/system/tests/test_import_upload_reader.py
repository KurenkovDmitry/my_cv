"""Тесты ограниченного чтения import candidate upload."""

from __future__ import annotations

import pytest
from app.modules.system.application.import_upload_reader import read_import_upload_with_limit
from app.modules.system.errors import ImportCandidateUploadTooLargeError


class _ChunkedUploadStream:
    """Детерминированный async stream для проверки чтения блоками."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = list(chunks)

    async def read(self, size: int = -1) -> bytes:
        """Возвращает следующий fixture chunk независимо от верхнего лимита."""

        del size
        return self._chunks.pop(0) if self._chunks else b""


async def test_import_upload_reader_returns_document_within_limit() -> None:
    """Собирает документ, когда общий размер не превышает policy."""

    document_bytes = await read_import_upload_with_limit(
        _ChunkedUploadStream([b"abc", b"def"]),
        maximum_size_bytes=6,
    )
    assert document_bytes == b"abcdef"


async def test_import_upload_reader_stops_after_limit_is_exceeded() -> None:
    """Возвращает стабильную domain error вместо неограниченного чтения."""

    with pytest.raises(ImportCandidateUploadTooLargeError, match="maximum allowed size"):
        await read_import_upload_with_limit(
            _ChunkedUploadStream([b"abcd", b"efg"]),
            maximum_size_bytes=6,
        )
