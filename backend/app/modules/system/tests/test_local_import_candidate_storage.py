"""Тесты целостности локального staged import storage."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.config.settings import Settings
from app.modules.system.errors import ImportCandidateIntegrityError
from app.modules.system.infrastructure.local_import_candidate_storage import (
    LocalImportCandidateStorage,
)


async def test_candidate_load_verifies_registry_checksum(tmp_path: Path) -> None:
    """Читает неизменённый candidate и отклоняет подмену staged-файла."""

    storage = LocalImportCandidateStorage(
        Settings(BACKUP_STORAGE_PATH=str(tmp_path)),
    )
    stored_document = await storage.write_candidate_document(
        source_file_name="candidate.json",
        document_bytes=b'{"snapshot":{"payload":{"version":"portfolio.v1"}}}',
    )

    loaded_document = await storage.load_candidate_document(
        stored_document.storage_path,
        expected_checksum_sha256=stored_document.checksum_sha256,
    )
    assert loaded_document["snapshot"]["payload"]["version"] == "portfolio.v1"

    absolute_candidate_path = tmp_path / "import-candidates" / stored_document.storage_path
    absolute_candidate_path.write_bytes(b'{"snapshot":{"payload":{"version":"tampered"}}}')

    with pytest.raises(ImportCandidateIntegrityError, match="integrity check failed"):
        await storage.load_candidate_document(
            stored_document.storage_path,
            expected_checksum_sha256=stored_document.checksum_sha256,
        )
