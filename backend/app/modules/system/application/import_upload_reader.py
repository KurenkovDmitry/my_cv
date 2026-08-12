"""Ограниченное чтение upload-потока кандидата импорта."""

from __future__ import annotations

from typing import Protocol

from app.modules.system.errors import ImportCandidateUploadTooLargeError

_UPLOAD_READ_CHUNK_BYTES = 64 * 1024


class AsyncImportUploadStream(Protocol):
    """Минимальный фасад асинхронного upload-потока без зависимости от FastAPI."""

    async def read(self, size: int = -1) -> bytes:
        """Читает не более `size` байт и возвращает пустой блок при EOF."""


async def read_import_upload_with_limit(
    upload_stream: AsyncImportUploadStream,
    *,
    maximum_size_bytes: int,
) -> bytes:
    """Читает upload частями и прерывается сразу после превышения лимита.

    Дополнительный байт не загружается одним большим `read()`: поток читается
    фиксированными блоками, а суммарный размер проверяется после каждого блока.
    Это защищает Python backend даже при обходе Nginx `client_max_body_size`.
    """

    document_buffer = bytearray()
    while len(document_buffer) <= maximum_size_bytes:
        remaining_bytes_with_overflow_marker = maximum_size_bytes - len(document_buffer) + 1
        read_size = min(_UPLOAD_READ_CHUNK_BYTES, remaining_bytes_with_overflow_marker)
        document_chunk = await upload_stream.read(read_size)
        if not document_chunk:
            break
        document_buffer.extend(document_chunk)
        if len(document_buffer) > maximum_size_bytes:
            raise ImportCandidateUploadTooLargeError(maximum_size_bytes)
    return bytes(document_buffer)
