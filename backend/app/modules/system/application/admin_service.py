"""Application-сервис mutation-path служебного admin/system-контура."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from app.modules.content.application.asset_bundle import (
    build_asset_bundle_entries,
    collect_referenced_asset_ids,
    extract_bundled_assets,
    restore_bundled_assets,
)
from app.modules.content.domain.asset_storage import ContentAssetStorage
from app.modules.content.domain.entities import (
    PortfolioSnapshotRecord,
    SnapshotRevisionAction,
    SnapshotRevisionContext,
)
from app.modules.content.domain.repository import (
    ContentAdminRepository,
    ContentSnapshotConcurrentWriteError,
)
from app.modules.content.domain.schema_validation import ContentSchemaValidator
from app.modules.content.errors import ContentSchemaValidationError
from app.modules.system.application.bundle_payloads import extract_portfolio_payload
from app.modules.system.application.import_field_review import (
    apply_import_field_patches,
    build_applied_import_field_values,
    build_import_field_review,
)
from app.modules.system.application.import_report import (
    apply_import_report_decisions,
    attach_import_review,
    read_import_report_from_candidate_document,
    summarize_import_report,
)
from app.modules.system.application.resume_import_converter import ResumeImportConverter
from app.modules.system.domain.entities import BackupArtifactRecord, ImportCandidateRecord
from app.modules.system.domain.repository import SystemAdminRepository
from app.modules.system.domain.storage import BackupBundleStorage, ImportCandidateStorage
from app.modules.system.errors import (
    ImportCandidateBaseVersionConflictError,
    ImportCandidateBaseVersionMissingError,
)
from sqlalchemy.ext.asyncio import AsyncSession

_RESUME_REPLACEABLE_SECTIONS = {"education", "experience", "profile", "projects", "skills"}
_RESUME_PROFILE_REVIEW_ROOTS = (
    "/profile/contacts",
    "/profile/displayName",
    "/profile/headline",
    "/profile/location",
    "/profile/summary",
)
_IMPORT_REPORT_VALIDATION_ERRORS_FIELD = "validationErrors"
_ALLOWED_IMPORT_FIELD_DECISIONS = {"keep_current", "merge", "replace", "skip"}
_IMPORT_REVIEW_NO_CONTENT_CHANGE_STATUS = "reviewed_no_change"


class SystemAdminService:
    """Оркестрирует backup/download/delete и staged import workflow админки."""

    def __init__(
        self,
        database_session: AsyncSession,
        content_repository: ContentAdminRepository,
        system_repository: SystemAdminRepository,
        backup_storage: BackupBundleStorage,
        import_candidate_storage: ImportCandidateStorage,
        resume_import_converter: ResumeImportConverter,
        asset_storage: ContentAssetStorage,
        content_schema_validator: ContentSchemaValidator,
    ) -> None:
        self._database_session = database_session
        self._content_repository = content_repository
        self._system_repository = system_repository
        self._backup_storage = backup_storage
        self._import_candidate_storage = import_candidate_storage
        self._resume_import_converter = resume_import_converter
        self._asset_storage = asset_storage
        self._content_schema_validator = content_schema_validator

    async def create_backup_artifact(
        self,
        *,
        snapshot_kind: str,
        backup_kind: str,
        actor_login: str,
        request_id: str | None,
    ) -> BackupArtifactRecord:
        """Создаёт новый file-backed backup по выбранному snapshot."""

        occurred_at = datetime.now(UTC)
        created_backup: BackupArtifactRecord | None = None

        try:
            snapshot_record = await self._content_repository.get_snapshot(snapshot_kind=snapshot_kind)
            created_backup = await self._create_backup_from_snapshot_record(
                snapshot_record=snapshot_record,
                backup_kind=backup_kind,
                registry_snapshot_kind=snapshot_kind,
                actor_login=actor_login,
            )
            await self._system_repository.append_audit_log(
                occurred_at=occurred_at,
                actor_login=actor_login,
                action_code="create_backup",
                entity_type="backup_artifact",
                entity_key=created_backup.backup_id,
                result_code="success",
                request_id=request_id,
                change_summary={
                    "snapshotKind": snapshot_kind,
                    "snapshotChecksumSha256": snapshot_record.content_checksum_sha256,
                    "backupChecksumSha256": created_backup.checksum_sha256,
                },
                metadata={
                    "backupKind": backup_kind,
                    "fileName": created_backup.file_name,
                },
            )
            await self._database_session.commit()
            return created_backup
        except Exception:
            await self._database_session.rollback()
            if created_backup is not None:
                await self._backup_storage.delete_bundle(created_backup.storage_path)
            raise

    async def delete_backup_artifact(
        self,
        *,
        backup_id: str,
        actor_login: str,
        request_id: str | None,
    ) -> BackupArtifactRecord:
        """Удаляет backup из registry и физически удаляет соответствующий bundle-файл."""

        occurred_at = datetime.now(UTC)
        deleted_backup = await self._system_repository.get_backup_artifact(backup_id=backup_id)

        try:
            await self._backup_storage.delete_bundle(deleted_backup.storage_path)
            deleted_backup = await self._system_repository.delete_backup_artifact(backup_id=backup_id)

            current_state = await self._system_repository.get_admin_content_state()
            if current_state.current_backup_artifact_id == backup_id:
                await self._system_repository.update_current_backup_artifact(None)

            await self._system_repository.append_audit_log(
                occurred_at=occurred_at,
                actor_login=actor_login,
                action_code="delete_backup",
                entity_type="backup_artifact",
                entity_key=deleted_backup.backup_id,
                result_code="success",
                request_id=request_id,
                change_summary={
                    "storagePath": deleted_backup.storage_path,
                    "fileName": deleted_backup.file_name,
                },
                metadata=None,
            )
            await self._database_session.commit()
            return deleted_backup
        except Exception:
            await self._database_session.rollback()
            raise

    async def resolve_backup_download_path(self, backup_id: str) -> Path:
        """Возвращает абсолютный путь к backup bundle для скачивания."""

        backup_record = await self._system_repository.get_backup_artifact(backup_id=backup_id)
        return await self._backup_storage.resolve_bundle_path(backup_record.storage_path)

    async def create_import_candidate(
        self,
        *,
        source_file_name: str,
        document_bytes: bytes,
        source_content_type: str | None,
        actor_login: str,
        request_id: str | None,
    ) -> ImportCandidateRecord:
        """Загружает file-backed import candidate и регистрирует его в БД."""

        occurred_at = datetime.now(UTC)
        stored_candidate_document = None

        try:
            conversion_result = await self._resume_import_converter.convert_to_portfolio_payload(
                source_file_name=source_file_name,
                document_bytes=document_bytes,
                source_content_type=source_content_type,
            )
            candidate_payload = conversion_result.payload
            source_type = conversion_result.source_type
            bundled_assets = conversion_result.bundled_assets
            current_draft_snapshot = await self._content_repository.get_snapshot(
                snapshot_kind="draft",
            )
            replaceable_sections = _resolve_replaceable_sections(
                candidate_payload,
                source_type=source_type,
            )
            review_fields = _filter_review_fields_by_sections(
                build_import_field_review(current_draft_snapshot.payload, candidate_payload),
                allowed_sections=replaceable_sections,
            )
            if source_type.startswith("resume_"):
                review_fields = _filter_resume_review_fields_by_provenance(
                    review_fields,
                    import_report=conversion_result.import_report,
                )
            base_version = (
                current_draft_snapshot.revision_id
                or current_draft_snapshot.content_checksum_sha256
            )
            import_report = attach_import_review(
                conversion_result.import_report,
                base_version=base_version,
                review_fields=review_fields,
            )
            try:
                self._content_schema_validator.validate(candidate_payload)
            except ContentSchemaValidationError as error:
                import_report = _append_content_schema_validation_error(
                    import_report,
                    error=error,
                )
            review_summary = _build_review_summary(
                candidate_payload,
                source_type=source_type,
                source_file_name=source_file_name,
                import_report=import_report,
            )
            warning_messages = _read_import_report_warning_messages(import_report)
            parse_status = _resolve_import_parse_status(import_report)
            normalized_candidate_document = {
                "bundleVersion": "portfolio.bundle.v2",
                "snapshot": {"payload": candidate_payload},
                "assets": bundled_assets,
                "importReport": import_report,
            }
            normalized_candidate_document_bytes = json.dumps(
                normalized_candidate_document,
                ensure_ascii=False,
                sort_keys=True,
                indent=2,
            ).encode("utf-8")
            normalized_candidate_file_name = _build_normalized_candidate_file_name(source_file_name)

            stored_candidate_document = await self._import_candidate_storage.write_candidate_document(
                source_file_name=normalized_candidate_file_name,
                document_bytes=normalized_candidate_document_bytes,
            )
            created_import_candidate = await self._system_repository.create_import_candidate(
                storage_disk=stored_candidate_document.storage_disk,
                storage_path=stored_candidate_document.storage_path,
                checksum_sha256=stored_candidate_document.checksum_sha256,
                content_schema_version=_extract_content_schema_version(candidate_payload),
                parse_status=parse_status,
                created_by_actor=actor_login,
                review_summary=review_summary,
                import_report=import_report,
            )
            await self._system_repository.mark_pending_import_candidate(
                created_import_candidate.import_candidate_id,
                last_import_status=parse_status,
                source_metadata_patch={
                    "lastSourceType": source_type,
                    "lastSourceFilename": source_file_name,
                    "normalizedCandidateFileName": normalized_candidate_file_name,
                    "warnings": warning_messages,
                },
            )
            await self._system_repository.append_audit_log(
                occurred_at=occurred_at,
                actor_login=actor_login,
                action_code="create_import_candidate",
                entity_type="import_candidate",
                entity_key=created_import_candidate.import_candidate_id,
                result_code=parse_status,
                request_id=request_id,
                change_summary={
                    "replaceableSections": review_summary["replaceableSections"],
                    "reportId": import_report["reportId"],
                    "baseVersion": base_version,
                },
                metadata={
                    "checksumSha256": created_import_candidate.checksum_sha256,
                    "contentSchemaVersion": created_import_candidate.content_schema_version,
                    "sourceType": source_type,
                    "sourceDigestSha256": _read_source_digest(import_report),
                },
            )
            await self._database_session.commit()
            return created_import_candidate
        except Exception:
            await self._database_session.rollback()
            if stored_candidate_document is not None:
                await self._import_candidate_storage.delete_candidate_document(stored_candidate_document.storage_path)
            raise

    async def apply_import_candidate_to_draft(
        self,
        *,
        import_candidate_id: str,
        replace_mode: str,
        sections: list[str] | None,
        fields: list[dict[str, object]] | None,
        field_decisions: list[dict[str, object]] | None,
        actor_login: str,
        request_id: str | None,
    ) -> tuple[PortfolioSnapshotRecord, BackupArtifactRecord | None, ImportCandidateRecord, list[str], list[str], str]:
        """Применяет candidate целиком, по разделам или по выбранным полям."""

        occurred_at = datetime.now(UTC)
        created_backup: BackupArtifactRecord | None = None

        import_candidate_record = await self._system_repository.get_import_candidate(
            import_candidate_id=import_candidate_id,
        )
        candidate_document = await self._import_candidate_storage.load_candidate_document(
            import_candidate_record.storage_path,
            expected_checksum_sha256=import_candidate_record.checksum_sha256,
        )
        candidate_payload = extract_portfolio_payload(candidate_document)
        bundled_assets = extract_bundled_assets(candidate_document)
        current_draft_snapshot = await self._content_repository.get_snapshot(snapshot_kind="draft")

        replaceable_sections = _pick_string_list(import_candidate_record.review_summary.get("replaceableSections"))
        can_replace_fully = import_candidate_record.review_summary.get("canReplaceFully") is True
        source_type = _read_candidate_source_type(import_candidate_record)
        import_report = import_candidate_record.import_report or read_import_report_from_candidate_document(
            candidate_document,
            candidate_payload=candidate_payload,
            source_file_name=_read_candidate_source_file_name(import_candidate_record),
            source_type=source_type,
            source_digest_sha256=import_candidate_record.checksum_sha256,
        )
        _raise_if_import_report_is_invalid(import_report)
        current_base_version = (
            current_draft_snapshot.revision_id
            or current_draft_snapshot.content_checksum_sha256
        )
        report_base_version = import_report.get("baseVersion")
        if not isinstance(report_base_version, str) or not report_base_version.strip():
            raise ImportCandidateBaseVersionMissingError()
        if report_base_version != current_base_version:
            raise ImportCandidateBaseVersionConflictError()
        _validate_replace_mode_for_source(
            replace_mode=replace_mode,
            source_type=source_type,
        )
        if replace_mode != "field_replace" and field_decisions:
            raise ValueError("fieldDecisions is supported only for field_replace.")

        applied_fields: list[str] = []
        if replace_mode == "field_replace":
            requested_fields = fields or []
            _validate_field_patch_sections(requested_fields, replaceable_sections=replaceable_sections)
            import_decisions, resolved_values = _build_import_decisions(
                replace_mode=replace_mode,
                fields=requested_fields,
                field_decisions=field_decisions or [],
                applied_sections=[],
                import_report=import_report,
            )
            if not requested_fields:
                if not import_decisions:
                    raise ValueError(
                        "Field review requires at least one explicit field decision.",
                    )
                return await self._commit_import_review_without_content_change(
                    import_candidate_id=import_candidate_id,
                    import_candidate_record=import_candidate_record,
                    import_report=import_report,
                    current_draft_snapshot=current_draft_snapshot,
                    import_decisions=import_decisions,
                    actor_login=actor_login,
                    request_id=request_id,
                    occurred_at=occurred_at,
                    source_type=source_type,
                )
            next_draft_payload, applied_fields = apply_import_field_patches(
                current_draft_snapshot.payload,
                candidate_payload,
                requested_fields,
            )
            resolved_values = build_applied_import_field_values(
                next_draft_payload,
                requested_fields,
            )
            applied_sections = sorted({path.removeprefix("/").split("/", 1)[0] for path in applied_fields})
        else:
            applied_sections = _resolve_applied_sections(
                replace_mode=replace_mode,
                replaceable_sections=replaceable_sections,
                requested_sections=sections or [],
                can_replace_fully=can_replace_fully,
            )
            next_draft_payload = _build_next_draft_payload(
                replace_mode=replace_mode,
                current_payload=current_draft_snapshot.payload,
                candidate_payload=candidate_payload,
                applied_sections=applied_sections,
            )
            import_decisions, resolved_values = _build_import_decisions(
                replace_mode=replace_mode,
                fields=fields or [],
                field_decisions=field_decisions or [],
                applied_sections=applied_sections,
                import_report=import_report,
            )

        next_draft_payload["version"] = _extract_content_schema_version(candidate_payload)
        next_draft_payload["draft"] = True
        current_requires_review = bool(current_draft_snapshot.payload.get("needsManualReview"))
        candidate_requires_review = bool(candidate_payload.get("needsManualReview"))
        next_draft_payload["needsManualReview"] = current_requires_review or candidate_requires_review
        self._content_schema_validator.validate(next_draft_payload)
        required_asset_ids = set(collect_referenced_asset_ids(next_draft_payload))
        applicable_bundled_assets = [
            asset_entry
            for asset_entry in bundled_assets
            if asset_entry.get("assetId") in required_asset_ids
        ]
        import_status = "applied_full" if replace_mode == "full_replace" else "applied_partial"
        warning_messages = _read_import_report_warning_messages(import_report)
        source_file_name = import_candidate_record.review_summary.get("sourceFileName")
        restored_asset_ids: list[str] = []

        try:
            created_backup = await self._create_backup_from_snapshot_record(
                snapshot_record=current_draft_snapshot,
                backup_kind="pre_replace_backup",
                registry_snapshot_kind="before_replace",
                actor_login=actor_login,
            )
            restored_asset_ids = await restore_bundled_assets(
                applicable_bundled_assets,
                self._asset_storage,
            )
            saved_snapshot = await self._content_repository.save_snapshot(
                snapshot_kind="draft",
                payload=next_draft_payload,
                content_schema_version=_extract_content_schema_version(next_draft_payload),
                content_checksum_sha256=_build_content_checksum(next_draft_payload),
                published_locale_codes=_extract_published_locale_codes(next_draft_payload),
                is_active=True,
                published_at=None,
                revision_context=SnapshotRevisionContext(
                    source_action=SnapshotRevisionAction.IMPORT_APPLY,
                    created_by_actor=actor_login,
                    request_id=request_id,
                    source_reference=import_candidate_id,
                    referenced_asset_ids=tuple(sorted(required_asset_ids)),
                ),
                expected_current_checksum_sha256=(
                    current_draft_snapshot.content_checksum_sha256
                ),
            )
            updated_import_report = apply_import_report_decisions(
                import_report,
                decisions_by_path=import_decisions,
                resolved_values_by_path=resolved_values,
                operation_status="applied",
            )
            updated_import_report["resultVersion"] = (
                saved_snapshot.revision_id or saved_snapshot.content_checksum_sha256
            )
            updated_import_report["baseVersion"] = updated_import_report["resultVersion"]
            updated_import_report["status"] = import_status
            import_candidate_record = await self._system_repository.update_import_candidate_report(
                import_candidate_id,
                import_report=updated_import_report,
            )
            await self._system_repository.complete_import_review(
                last_import_status=import_status,
                last_imported_at=occurred_at,
                source_metadata_patch={
                    "lastSourceType": source_type if isinstance(source_type, str) and source_type else "import_bundle",
                    "lastSourceFilename": (
                        source_file_name
                        if isinstance(source_file_name, str) and source_file_name
                        else Path(import_candidate_record.storage_path).name
                    ),
                    "lastAppliedImportCandidateId": import_candidate_id,
                    "manualOverrides": [],
                    "warnings": warning_messages,
                },
            )
            await self._system_repository.append_audit_log(
                occurred_at=occurred_at,
                actor_login=actor_login,
                action_code="apply_import_candidate",
                entity_type="import_candidate",
                entity_key=import_candidate_id,
                result_code=import_status,
                request_id=request_id,
                change_summary={
                    "replaceMode": replace_mode,
                    "appliedSections": applied_sections,
                    "appliedFieldCount": len(applied_fields),
                    "fieldDecisionCounts": _summarize_import_decisions(import_decisions),
                    "draftChecksumSha256": saved_snapshot.content_checksum_sha256,
                },
                metadata={
                    "backupArtifactId": created_backup.backup_id if created_backup else None,
                    "candidateChecksumSha256": import_candidate_record.checksum_sha256,
                    "sourceDigestSha256": _read_source_digest(updated_import_report),
                    "baseVersion": current_base_version,
                    "createdVersion": updated_import_report["resultVersion"],
                    "reportId": updated_import_report.get("reportId"),
                },
            )
            await self._database_session.commit()
            return (
                saved_snapshot,
                created_backup,
                import_candidate_record,
                applied_sections,
                applied_fields,
                replace_mode,
            )
        except Exception as error:
            await self._database_session.rollback()
            if created_backup is not None:
                await self._backup_storage.delete_bundle(created_backup.storage_path)
            for restored_asset_id in restored_asset_ids:
                await self._asset_storage.delete_asset(restored_asset_id)
            if isinstance(error, ContentSnapshotConcurrentWriteError):
                raise ImportCandidateBaseVersionConflictError() from error
            raise

    async def _commit_import_review_without_content_change(
        self,
        *,
        import_candidate_id: str,
        import_candidate_record: ImportCandidateRecord,
        import_report: dict[str, object],
        current_draft_snapshot: PortfolioSnapshotRecord,
        import_decisions: dict[str, str],
        actor_login: str,
        request_id: str | None,
        occurred_at: datetime,
        source_type: str,
    ) -> tuple[PortfolioSnapshotRecord, None, ImportCandidateRecord, list[str], list[str], str]:
        """Фиксирует keep/skip review без backup и новой content revision.

        Путь используется только когда request не содержит field patches. Он
        обновляет защищённый Import Report и audit в одной DB-транзакции, но не
        вызывает content repository и file-backed backup storage.
        """

        current_version = (
            current_draft_snapshot.revision_id
            or current_draft_snapshot.content_checksum_sha256
        )
        updated_import_report = apply_import_report_decisions(
            import_report,
            decisions_by_path=import_decisions,
            operation_status="reviewed",
        )
        updated_import_report["baseVersion"] = current_version
        updated_import_report["resultVersion"] = current_version
        updated_import_report["status"] = _IMPORT_REVIEW_NO_CONTENT_CHANGE_STATUS
        source_file_name = import_candidate_record.review_summary.get("sourceFileName")

        try:
            updated_import_candidate = await self._system_repository.update_import_candidate_report(
                import_candidate_id,
                import_report=updated_import_report,
            )
            await self._system_repository.complete_import_review(
                last_import_status=_IMPORT_REVIEW_NO_CONTENT_CHANGE_STATUS,
                last_imported_at=occurred_at,
                source_metadata_patch={
                    "lastSourceType": source_type,
                    "lastSourceFilename": (
                        source_file_name
                        if isinstance(source_file_name, str) and source_file_name
                        else Path(import_candidate_record.storage_path).name
                    ),
                    "lastAppliedImportCandidateId": import_candidate_id,
                    "manualOverrides": [],
                    "warnings": _read_import_report_warning_messages(updated_import_report),
                },
            )
            await self._system_repository.append_audit_log(
                occurred_at=occurred_at,
                actor_login=actor_login,
                action_code="review_import_candidate_fields",
                entity_type="import_candidate",
                entity_key=import_candidate_id,
                result_code=_IMPORT_REVIEW_NO_CONTENT_CHANGE_STATUS,
                request_id=request_id,
                change_summary={
                    "replaceMode": "field_replace",
                    "appliedSections": [],
                    "appliedFieldCount": 0,
                    "fieldDecisionCounts": _summarize_import_decisions(import_decisions),
                    "draftChecksumSha256": current_draft_snapshot.content_checksum_sha256,
                },
                metadata={
                    "candidateChecksumSha256": import_candidate_record.checksum_sha256,
                    "sourceDigestSha256": _read_source_digest(updated_import_report),
                    "baseVersion": current_version,
                    "resultVersion": current_version,
                    "reportId": updated_import_report.get("reportId"),
                },
            )
            await self._database_session.commit()
            return (
                current_draft_snapshot,
                None,
                updated_import_candidate,
                [],
                [],
                "field_replace",
            )
        except Exception:
            await self._database_session.rollback()
            raise

    async def get_import_candidate_field_review(
        self,
        *,
        import_candidate_id: str,
    ) -> tuple[ImportCandidateRecord, list[dict[str, object]]]:
        """Возвращает актуальный полевой diff candidate относительно текущего draft."""

        import_candidate_record = await self._system_repository.get_import_candidate(
            import_candidate_id=import_candidate_id,
        )
        candidate_document = await self._import_candidate_storage.load_candidate_document(
            import_candidate_record.storage_path,
            expected_checksum_sha256=import_candidate_record.checksum_sha256,
        )
        candidate_payload = extract_portfolio_payload(candidate_document)
        current_draft_snapshot = await self._content_repository.get_snapshot(snapshot_kind="draft")
        replaceable_sections = _pick_string_list(
            import_candidate_record.review_summary.get("replaceableSections"),
        )
        review_fields = build_import_field_review(current_draft_snapshot.payload, candidate_payload)
        review_fields = _filter_review_fields_by_sections(
            review_fields,
            allowed_sections=replaceable_sections,
        )
        if _read_candidate_source_type(import_candidate_record).startswith("resume_"):
            import_report = import_candidate_record.import_report or read_import_report_from_candidate_document(
                candidate_document,
                candidate_payload=candidate_payload,
                source_file_name=_read_candidate_source_file_name(import_candidate_record),
                source_type=_read_candidate_source_type(import_candidate_record),
                source_digest_sha256=import_candidate_record.checksum_sha256,
            )
            review_fields = _filter_resume_review_fields_by_provenance(
                review_fields,
                import_report=import_report,
            )
        return import_candidate_record, review_fields

    async def get_import_candidate_report(
        self,
        *,
        import_candidate_id: str,
    ) -> tuple[ImportCandidateRecord, dict[str, object]]:
        """Возвращает полный защищённый report без загрузки его в list endpoint."""

        import_candidate_record = await self._system_repository.get_import_candidate(
            import_candidate_id=import_candidate_id,
        )
        candidate_document = await self._import_candidate_storage.load_candidate_document(
            import_candidate_record.storage_path,
            expected_checksum_sha256=import_candidate_record.checksum_sha256,
        )
        if import_candidate_record.import_report is not None:
            return import_candidate_record, import_candidate_record.import_report

        candidate_payload = extract_portfolio_payload(candidate_document)
        import_report = read_import_report_from_candidate_document(
            candidate_document,
            candidate_payload=candidate_payload,
            source_file_name=_read_candidate_source_file_name(import_candidate_record),
            source_type=_read_candidate_source_type(import_candidate_record),
            source_digest_sha256=import_candidate_record.checksum_sha256,
        )
        return import_candidate_record, import_report

    async def _create_backup_from_snapshot_record(
        self,
        *,
        snapshot_record: PortfolioSnapshotRecord,
        backup_kind: str,
        registry_snapshot_kind: str,
        actor_login: str,
    ) -> BackupArtifactRecord:
        """Создаёт backup по уже загруженному snapshot без хранения полного payload в БД."""

        exported_at = datetime.now(UTC)
        bundled_assets = await build_asset_bundle_entries(
            snapshot_record.payload,
            self._asset_storage,
        )
        bundle_payload: dict[str, object] = {
            "bundleVersion": "portfolio.bundle.v2",
            "exportedAt": exported_at.isoformat().replace("+00:00", "Z"),
            "backupKind": backup_kind,
            "snapshotKind": registry_snapshot_kind,
            "snapshot": {
                "snapshotKind": snapshot_record.snapshot_kind,
                "contentSchemaVersion": snapshot_record.content_schema_version,
                "contentChecksumSha256": snapshot_record.content_checksum_sha256,
                "updatedAt": snapshot_record.updated_at,
                "payload": snapshot_record.payload,
            },
            "assets": bundled_assets,
        }
        stored_bundle = await self._backup_storage.write_bundle(
            snapshot_kind=registry_snapshot_kind,
            backup_kind=backup_kind,
            bundle_payload=bundle_payload,
        )

        try:
            backup_record = await self._system_repository.create_backup_artifact(
                backup_kind=backup_kind,
                snapshot_kind=registry_snapshot_kind,
                storage_disk=stored_bundle.storage_disk,
                storage_path=stored_bundle.storage_path,
                file_size_bytes=stored_bundle.file_size_bytes,
                checksum_sha256=stored_bundle.checksum_sha256,
                content_schema_version=snapshot_record.content_schema_version,
                snapshot_checksum_sha256=snapshot_record.content_checksum_sha256,
                created_by_actor=actor_login,
                backup_metadata={
                    "fileName": stored_bundle.file_name,
                    "exportedAt": bundle_payload["exportedAt"],
                    "bundleVersion": bundle_payload["bundleVersion"],
                },
            )
            await self._system_repository.update_current_backup_artifact(backup_record.backup_id)
            return backup_record
        except Exception:
            await self._backup_storage.delete_bundle(stored_bundle.storage_path)
            raise


def _build_content_checksum(payload: dict[str, object]) -> str:
    """Строит стабильную контрольную сумму snapshot payload."""

    normalized_payload = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(normalized_payload).hexdigest()


def _extract_content_schema_version(payload: dict[str, object]) -> str:
    """Извлекает версию контентной схемы из payload или возвращает безопасный default."""

    version = payload.get("version")
    return version if isinstance(version, str) and version else "portfolio.v1"


def _extract_published_locale_codes(payload: dict[str, object]) -> list[str]:
    """Извлекает список опубликованных локалей без лишних join или подтаблиц."""

    localization_block = payload.get("localization")
    if not isinstance(localization_block, dict):
        return []

    supported_locales = localization_block.get("supportedLocales")
    if not isinstance(supported_locales, list):
        return []

    return [locale_code for locale_code in supported_locales if isinstance(locale_code, str)]


def _build_warning_messages(candidate_payload: dict[str, object]) -> list[str]:
    """Возвращает компактный список предупреждений по кандидату импорта."""

    warning_messages: list[str] = []
    if candidate_payload.get("needsManualReview") is True:
        warning_messages.append("Candidate payload still requests manual review.")
    return warning_messages


def _build_review_summary(
    candidate_payload: dict[str, object],
    *,
    source_type: str,
    source_file_name: str,
    import_report: dict[str, object],
) -> dict[str, object]:
    """Строит компактный review summary для staged import candidate."""

    report_summary = summarize_import_report(import_report)
    replaceable_sections = _resolve_replaceable_sections(
        candidate_payload,
        source_type=source_type,
    )
    validation_errors_count = report_summary["validationErrorsCount"]
    is_full_portfolio_document = source_type in {"import_bundle", "portfolio_json"}

    return {
        "replaceableSections": replaceable_sections,
        "warningsCount": report_summary["warningsCount"],
        "canReplaceFully": (
            is_full_portfolio_document
            and bool(replaceable_sections)
            and validation_errors_count == 0
        ),
        "sourceType": source_type,
        "sourceFileName": Path(source_file_name.replace("\\", "/")).name,
        "detectedLayout": import_report.get("detectedLayout"),
        "detectedSections": _pick_string_list(import_report.get("detectedSections")),
        "reportSummary": report_summary,
    }


def _resolve_replaceable_sections(
    candidate_payload: dict[str, object],
    *,
    source_type: str,
) -> list[str]:
    """Ограничивает resume candidate только данными, извлекаемыми из CV."""

    replaceable_sections = {
        top_level_key
        for top_level_key in candidate_payload
        if top_level_key not in {"version", "draft", "needsManualReview", "importMetadata"}
    }
    if source_type.startswith("resume_"):
        replaceable_sections &= _RESUME_REPLACEABLE_SECTIONS
    return sorted(replaceable_sections)


def _filter_review_fields_by_sections(
    review_fields: list[dict[str, object]],
    *,
    allowed_sections: list[str],
) -> list[dict[str, object]]:
    """Не показывает и не предлагает изменения за пределами safe replace scope."""

    allowed_section_set = set(allowed_sections)
    return [
        review_field
        for review_field in review_fields
        if _read_path_section(review_field.get("path")) in allowed_section_set
    ]


def _filter_resume_review_fields_by_provenance(
    review_fields: list[dict[str, object]],
    *,
    import_report: dict[str, object],
) -> list[dict[str, object]]:
    """Оставляет в review только значения, подтверждённые исходным CV.

    Importer добавляет schema-каркас, производные ID и безопасные значения по
    умолчанию. Они нужны для валидного candidate, но не являются данными резюме
    и поэтому не должны предлагаться как замена ручного контента. Для новых
    элементов списка разрешается родительский patch, если хотя бы один его
    скаляр имеет `source_document` provenance. Stable ID канонизируются, потому
    что field diff может выровнять ID candidate с существующей записью.
    """

    missing_path_prefixes = {
        normalized_path
        for issue in _read_report_items(import_report, "missingFields")
        if isinstance((issue_path := issue.get("path")), str)
        and (normalized_path := _canonicalize_import_review_path(issue_path))
    }
    source_document_paths: set[str] = set()
    for provenance_entry in _read_report_items(import_report, "provenance"):
        provenance_path = provenance_entry.get("path")
        if provenance_entry.get("sourceKind") != "source_document":
            continue
        if not isinstance(provenance_path, str) or not _is_resume_review_path_allowed(provenance_path):
            continue
        normalized_provenance_path = _canonicalize_import_review_path(provenance_path)
        if any(
            _is_same_or_descendant_path(normalized_provenance_path, missing_path)
            for missing_path in missing_path_prefixes
        ):
            continue
        source_document_paths.add(normalized_provenance_path)

    filtered_review_fields: list[dict[str, object]] = []
    for review_field in review_fields:
        if review_field.get("operation") == "remove":
            continue
        review_path = review_field.get("path")
        if not isinstance(review_path, str) or not _is_resume_review_path_allowed(review_path):
            continue
        normalized_review_path = _canonicalize_import_review_path(review_path)
        if any(
            _is_same_or_descendant_path(source_path, normalized_review_path)
            for source_path in source_document_paths
        ):
            filtered_review_fields.append(review_field)
    return filtered_review_fields


def _is_resume_review_path_allowed(field_path: str) -> bool:
    """Применяет явный allow-list секций и полей profile для импорта CV."""

    top_level_section = _read_path_section(field_path)
    if top_level_section in {"education", "experience", "projects", "skills"}:
        return True
    if top_level_section != "profile":
        return False
    return any(
        _is_same_or_descendant_path(field_path, profile_root)
        for profile_root in _RESUME_PROFILE_REVIEW_ROOTS
    )


def _canonicalize_import_review_path(field_path: str) -> str:
    """Скрывает нестабильные ID элементов для сопоставления diff и provenance."""

    canonical_segments = [
        "@id=*" if segment.startswith("@id=") else segment
        for segment in field_path.split("/")
    ]
    return "/".join(canonical_segments).rstrip("/") or "/"


def _is_same_or_descendant_path(field_path: str, path_prefix: str) -> bool:
    """Проверяет JSON-path по границе сегмента, а не строковому префиксу."""

    return field_path == path_prefix or field_path.startswith(f"{path_prefix}/")


def _resolve_import_parse_status(import_report: dict[str, object]) -> str:
    """Определяет registry status из структурированной диагностики report."""

    if _read_report_items(import_report, _IMPORT_REPORT_VALIDATION_ERRORS_FIELD):
        return "invalid"
    if any(
        _read_report_items(import_report, field_name)
        for field_name in ("warnings", "missingFields", "conflicts")
    ):
        return "warning"
    return "parsed"


def _raise_if_import_report_is_invalid(import_report: dict[str, object]) -> None:
    """Блокирует применение candidate с validation errors до создания backup."""

    if _read_report_items(import_report, _IMPORT_REPORT_VALIDATION_ERRORS_FIELD):
        raise ValueError("Import candidate has validation errors and cannot be applied.")


def _append_content_schema_validation_error(
    import_report: dict[str, object],
    *,
    error: ContentSchemaValidationError,
) -> dict[str, object]:
    """Добавляет безопасную schema-ошибку в report, сохраняя candidate для review."""

    validation_errors = _read_report_items(
        import_report,
        _IMPORT_REPORT_VALIDATION_ERRORS_FIELD,
    )
    schema_error = {
        "code": error.code,
        "message": str(error),
        "path": error.path,
        "details": {"validationRule": error.validation_rule},
    }
    is_duplicate = any(
        validation_error.get("code") == schema_error["code"]
        and validation_error.get("path") == schema_error["path"]
        and validation_error.get("details") == schema_error["details"]
        for validation_error in validation_errors
    )
    if not is_duplicate:
        validation_errors.append(schema_error)

    enriched_report = dict(import_report)
    enriched_report[_IMPORT_REPORT_VALIDATION_ERRORS_FIELD] = validation_errors
    return enriched_report


def _read_import_report_warning_messages(import_report: dict[str, object]) -> list[str]:
    """Возвращает безопасные сообщения warnings без значений полей CV."""

    return [
        message
        for warning in _read_report_items(import_report, "warnings")
        if isinstance((message := warning.get("message")), str)
    ]


def _read_report_items(import_report: dict[str, object], field_name: str) -> list[dict[str, object]]:
    """Безопасно читает структурированный список report."""

    report_items = import_report.get(field_name)
    if not isinstance(report_items, list):
        return []
    return [report_item for report_item in report_items if isinstance(report_item, dict)]


def _validate_field_patch_sections(
    fields: list[dict[str, object]],
    *,
    replaceable_sections: list[str],
) -> None:
    """Отклоняет ручной patch вне объявленного safe replace scope."""

    allowed_section_set = set(replaceable_sections)
    invalid_paths = [
        field_patch.get("path")
        for field_patch in fields
        if _read_path_section(field_patch.get("path")) not in allowed_section_set
    ]
    if invalid_paths:
        raise ValueError("Field patches contain paths outside the candidate replace scope.")


def _validate_replace_mode_for_source(*, replace_mode: str, source_type: str) -> None:
    """Запрещает секционную замену CV, содержащего системные template-default значения."""

    if source_type.startswith("resume_") and replace_mode != "field_replace":
        raise ValueError("Resume import candidates support only field_replace.")


def _build_import_decisions(
    *,
    replace_mode: str,
    fields: list[dict[str, object]],
    field_decisions: list[dict[str, object]],
    applied_sections: list[str],
    import_report: dict[str, object],
) -> tuple[dict[str, str], dict[str, object]]:
    """Преобразует apply request в решения report без записи значений в audit."""

    comparison_paths = {
        field_path
        for comparison in _read_report_items(import_report, "comparisons")
        if isinstance((field_path := comparison.get("path")), str)
    }
    decisions_by_path = _normalize_explicit_field_decisions(
        field_decisions,
        comparison_paths=comparison_paths,
    )
    resolved_values_by_path: dict[str, object] = {}
    if replace_mode == "field_replace":
        patch_paths: set[str] = set()
        for field_patch in fields:
            field_path = field_patch.get("path")
            operation = field_patch.get("operation")
            if not isinstance(field_path, str) or not field_path.startswith("/"):
                raise ValueError("Every field patch must contain a valid JSON pointer path.")
            if operation not in {"merge", "remove", "set"}:
                raise ValueError(f"Field patch '{field_path}' has an unsupported operation.")
            if field_path in patch_paths:
                raise ValueError(f"Field patch path '{field_path}' is duplicated.")
            if field_path not in comparison_paths:
                raise ValueError(f"Field patch '{field_path}' is not present in the import report.")
            patch_decision = "merge" if operation == "merge" else "replace"
            explicit_decision = decisions_by_path.get(field_path)
            if explicit_decision is not None and explicit_decision != patch_decision:
                raise ValueError(
                    f"Field decision for '{field_path}' conflicts with its patch operation.",
                )
            decisions_by_path[field_path] = patch_decision
            patch_paths.add(field_path)
        decisions_without_patch = sorted(
            field_path
            for field_path, decision in decisions_by_path.items()
            if decision in {"merge", "replace"} and field_path not in patch_paths
        )
        if decisions_without_patch:
            raise ValueError(
                "Every replace or merge field decision must have a matching field patch.",
            )
        return decisions_by_path, resolved_values_by_path

    if field_decisions:
        raise ValueError("fieldDecisions is supported only for field_replace.")
    applied_section_set = set(applied_sections)
    for comparison in _read_report_items(import_report, "comparisons"):
        field_path = comparison.get("path")
        if isinstance(field_path, str) and _read_path_section(field_path) in applied_section_set:
            decisions_by_path[field_path] = "replace"
    return decisions_by_path, resolved_values_by_path


def _normalize_explicit_field_decisions(
    field_decisions: list[dict[str, object]],
    *,
    comparison_paths: set[str],
) -> dict[str, str]:
    """Проверяет явные решения пользователя только по полям защищённого report."""

    normalized_decisions: dict[str, str] = {}
    for field_decision in field_decisions:
        field_path = field_decision.get("path")
        decision = field_decision.get("decision")
        if not isinstance(field_path, str) or not field_path.startswith("/"):
            raise ValueError("Every field decision must contain a valid JSON pointer path.")
        if not isinstance(decision, str) or decision not in _ALLOWED_IMPORT_FIELD_DECISIONS:
            raise ValueError(f"Field decision '{field_path}' is not supported.")
        if field_path in normalized_decisions:
            raise ValueError(f"Field decision path '{field_path}' is duplicated.")
        if field_path not in comparison_paths:
            raise ValueError(f"Field decision '{field_path}' is not present in the import report.")
        normalized_decisions[field_path] = decision
    return normalized_decisions


def _summarize_import_decisions(decisions_by_path: dict[str, str]) -> dict[str, int]:
    """Агрегирует решения для audit без JSON paths и потенциальных персональных данных."""

    decision_counts: dict[str, int] = {}
    for decision in decisions_by_path.values():
        if decision in _ALLOWED_IMPORT_FIELD_DECISIONS:
            decision_counts[decision] = decision_counts.get(decision, 0) + 1
    return dict(sorted(decision_counts.items()))


def _read_candidate_source_file_name(import_candidate_record: ImportCandidateRecord) -> str:
    """Возвращает защищённое source filename или имя stored candidate."""

    source_file_name = import_candidate_record.review_summary.get("sourceFileName")
    return source_file_name if isinstance(source_file_name, str) else Path(import_candidate_record.storage_path).name


def _read_candidate_source_type(import_candidate_record: ImportCandidateRecord) -> str:
    """Возвращает source type старого candidate для report fallback."""

    source_type = import_candidate_record.review_summary.get("sourceType")
    return source_type if isinstance(source_type, str) else "import_bundle"


def _read_source_digest(import_report: dict[str, object]) -> str | None:
    """Извлекает digest источника для audit без содержимого документа."""

    source_metadata = import_report.get("source")
    source_digest = source_metadata.get("digestSha256") if isinstance(source_metadata, dict) else None
    return source_digest if isinstance(source_digest, str) else None


def _read_path_section(path_value: object) -> str | None:
    """Извлекает top-level section из JSON pointer."""

    if not isinstance(path_value, str) or not path_value.startswith("/"):
        return None
    return path_value.removeprefix("/").split("/", 1)[0]


def _build_normalized_candidate_file_name(source_file_name: str) -> str:
    """Строит имя нормализованного import candidate JSON с сохранением source stem."""

    source_stem = Path(source_file_name).stem or "import-candidate"
    return f"{source_stem}.portfolio.v1.json"


def _pick_string_list(value: object) -> list[str]:
    """Оставляет только строковые значения из потенциально произвольного списка."""

    if not isinstance(value, list):
        return []

    return [entry for entry in value if isinstance(entry, str)]


def _resolve_applied_sections(
    *,
    replace_mode: str,
    replaceable_sections: list[str],
    requested_sections: list[str],
    can_replace_fully: bool,
) -> list[str]:
    """Проверяет допустимость набора разделов для partial/full replace."""

    if replace_mode not in {"full_replace", "partial_replace"}:
        raise ValueError("replaceMode must be either 'full_replace' or 'partial_replace'.")

    if replace_mode == "full_replace":
        if not can_replace_fully:
            raise ValueError("Full replace is allowed only for a validated portfolio document or bundle.")
        if not replaceable_sections:
            raise ValueError("Import candidate does not contain replaceable sections.")
        return replaceable_sections

    normalized_sections = sorted({section_name for section_name in requested_sections if section_name})
    if not normalized_sections:
        raise ValueError("Partial replace requires at least one selected section.")

    unknown_sections = [section_name for section_name in normalized_sections if section_name not in replaceable_sections]
    if unknown_sections:
        raise ValueError(
            f"Partial replace received unknown sections: {', '.join(unknown_sections)}.",
        )

    return normalized_sections


def _build_next_draft_payload(
    *,
    replace_mode: str,
    current_payload: dict[str, object],
    candidate_payload: dict[str, object],
    applied_sections: list[str],
) -> dict[str, object]:
    """Строит следующий draft payload после полной или выборочной замены."""

    if replace_mode == "full_replace":
        next_payload = dict(candidate_payload)
    else:
        next_payload = dict(current_payload)
        for section_name in applied_sections:
            next_payload[section_name] = candidate_payload[section_name]

    next_payload["version"] = _extract_content_schema_version(candidate_payload)
    next_payload["draft"] = True
    next_payload["needsManualReview"] = bool(current_payload.get("needsManualReview")) or bool(
        candidate_payload.get("needsManualReview"),
    )
    return next_payload
