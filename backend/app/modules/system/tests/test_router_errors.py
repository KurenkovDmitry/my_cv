"""Тесты стабильного HTTP-маппинга ошибок system-модуля."""

import io
import json

from app.config.settings import Settings
from app.modules.content.domain.repository import ContentSnapshotNotFoundError
from app.modules.content.errors import ContentSchemaValidationError
from app.modules.system.api.requests import ApplyImportCandidateRequest, CreateBackupArtifactRequest
from app.modules.system.api.router import (
    apply_import_candidate_to_draft,
    create_backup_artifact,
    create_import_candidate,
    get_import_candidate_report,
    router,
)
from app.modules.system.domain.repository import ImportCandidateNotFoundError
from app.modules.system.errors import (
    ImportCandidateBaseVersionConflictError,
    ImportCandidateBaseVersionMissingError,
    ImportCandidateIntegrityError,
    InvalidImportCandidateDocumentError,
    ResumeImportConversionError,
)
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from starlette.requests import Request


class _MissingSnapshotSystemAdminService:
    """Имитирует первый запуск, когда сохраняемый draft ещё не создан."""

    async def create_backup_artifact(self, **_: object) -> None:
        raise ContentSnapshotNotFoundError("Draft snapshot is not available.")


class _FailedResumeImportAdminService:
    """Имитирует ожидаемый отказ дочернего процесса CV importer."""

    async def create_import_candidate(self, **_: object) -> None:
        raise ResumeImportConversionError()


class _InvalidDocumentImportAdminService:
    """Имитирует безопасное отклонение формата или сигнатуры документа."""

    async def create_import_candidate(self, **_: object) -> None:
        raise InvalidImportCandidateDocumentError()


class _SchemaRejectedImportAdminService:
    """Имитирует отклонение итогового draft актуальной content schema."""

    async def apply_import_candidate_to_draft(self, **_: object) -> None:
        """Возвращает безопасную component-ошибку без значения невалидного поля."""

        raise ContentSchemaValidationError(
            path="/profile/contacts/0/value",
            validation_rule="format",
            message="Sensitive input must not be exposed.",
        )


class _ImportReportFailureAdminService:
    """Возвращает настроенную ошибку чтения защищённого Import Report."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    async def get_import_candidate_report(self, **_: object) -> None:
        """Имитирует отказ repository или checksum-проверки."""

        raise self._error


class _ApplyFailureAdminService:
    """Возвращает настроенную доменную ошибку применения candidate."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    async def apply_import_candidate_to_draft(self, **_: object) -> None:
        """Имитирует отказ до изменения draft и создания backup."""

        raise self._error


class _UnsafeValueErrorImportAdminService:
    """Имитирует необработанный ValueError с потенциально приватным именем файла."""

    async def create_import_candidate(self, **_: object) -> None:
        """Проверяет, что внутренний текст исключения не попадёт в API."""

        raise ValueError("Internal parser failed for ivan-private-resume.pdf")


def _build_request() -> Request:
    """Создаёт HTTP request с воспроизводимым traceId для contract-тестов."""

    request = Request({"type": "http", "headers": []})
    request.state.request_id = "trace-import-test"
    return request


def _read_error_payload(response: JSONResponse) -> dict[str, object]:
    """Декодирует JSONResponse для проверки стабильного error envelope."""

    decoded_payload = json.loads(response.body)
    assert isinstance(decoded_payload, dict)
    return decoded_payload


async def test_create_backup_returns_not_found_when_snapshot_is_missing() -> None:
    """Не позволяет превращать ожидаемое отсутствие snapshot в ответ 500."""

    request = Request({"type": "http", "headers": []})
    request_payload = CreateBackupArtifactRequest(
        snapshotKind="draft",
        backupKind="manual_backup",
    )

    try:
        await create_backup_artifact(
            request_payload=request_payload,
            request=request,
            system_admin_service=_MissingSnapshotSystemAdminService(),  # type: ignore[arg-type]
        )
    except HTTPException as error:
        assert error.status_code == 404
        assert error.detail == "Draft snapshot is not available."
    else:
        raise AssertionError("Expected missing snapshot to be mapped to HTTP 404.")


async def test_resume_import_subprocess_failure_returns_safe_bad_request() -> None:
    """Преобразует безопасную ошибку converter-а в 400 без внутренних деталей."""

    request = _build_request()
    uploaded_file = UploadFile(filename="resume.md", file=io.BytesIO(b"# Resume"))

    response = await create_import_candidate(
        request=request,
        file=uploaded_file,
        system_admin_service=_FailedResumeImportAdminService(),  # type: ignore[arg-type]
        settings=Settings(RESUME_IMPORT_MAX_UPLOAD_BYTES=1024),
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    assert _read_error_payload(response) == {
        "code": "RESUME_IMPORT_CONVERSION_FAILED",
        "message": "Resume document could not be converted to portfolio.v1.",
        "details": {"operation": "createImportCandidate"},
        "traceId": "trace-import-test",
    }


async def test_invalid_import_document_returns_specific_error_code() -> None:
    """Сохраняет различимый код input-validation без содержимого документа."""

    uploaded_file = UploadFile(filename="resume.md", file=io.BytesIO(b"# Resume"))
    response = await create_import_candidate(
        request=_build_request(),
        file=uploaded_file,
        system_admin_service=_InvalidDocumentImportAdminService(),  # type: ignore[arg-type]
        settings=Settings(RESUME_IMPORT_MAX_UPLOAD_BYTES=1024),
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    assert _read_error_payload(response)["code"] == "INVALID_IMPORT_CANDIDATE_DOCUMENT"


async def test_import_schema_failure_returns_safe_unprocessable_content() -> None:
    """Отдаёт 422 и стабильное сообщение без исходного значения или traceback."""

    request = _build_request()
    request_payload = ApplyImportCandidateRequest(replaceMode="partial_replace")

    response = await apply_import_candidate_to_draft(
        import_candidate_id="candidate-1",
        request_payload=request_payload,
        request=request,
        system_admin_service=_SchemaRejectedImportAdminService(),  # type: ignore[arg-type]
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 422
    error_payload = _read_error_payload(response)
    assert error_payload == {
        "code": "CONTENT_SCHEMA_VALIDATION_FAILED",
        "message": "Portfolio snapshot does not match its content schema.",
        "details": {
            "path": "/profile/contacts/0/value",
            "validationRule": "format",
        },
        "traceId": "trace-import-test",
    }
    assert "Sensitive input" not in response.body.decode("utf-8")


async def test_import_upload_too_large_returns_stable_error_contract() -> None:
    """Отдаёт 413 с лимитом и traceId, не читая payload целиком."""

    request = _build_request()
    maximum_upload_size = 1024
    uploaded_file = UploadFile(
        filename="resume.md",
        file=io.BytesIO(b"x" * (maximum_upload_size + 1)),
    )

    response = await create_import_candidate(
        request=request,
        file=uploaded_file,
        system_admin_service=_FailedResumeImportAdminService(),  # type: ignore[arg-type]
        settings=Settings(RESUME_IMPORT_MAX_UPLOAD_BYTES=maximum_upload_size),
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 413
    assert _read_error_payload(response) == {
        "code": "IMPORT_CANDIDATE_UPLOAD_TOO_LARGE",
        "message": "Import candidate exceeds the maximum allowed size of 1024 bytes.",
        "details": {"maximumSizeBytes": maximum_upload_size},
        "traceId": "trace-import-test",
    }


async def test_unknown_import_value_error_does_not_expose_private_file_name() -> None:
    """Маскирует текст неизвестного parser ValueError стабильным сообщением."""

    request = _build_request()
    uploaded_file = UploadFile(filename="resume.md", file=io.BytesIO(b"# Resume"))

    response = await create_import_candidate(
        request=request,
        file=uploaded_file,
        system_admin_service=_UnsafeValueErrorImportAdminService(),  # type: ignore[arg-type]
        settings=Settings(RESUME_IMPORT_MAX_UPLOAD_BYTES=1024),
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    error_payload = _read_error_payload(response)
    assert error_payload["code"] == "INVALID_IMPORT_CANDIDATE_REQUEST"
    assert error_payload["traceId"] == "trace-import-test"
    assert "ivan-private-resume.pdf" not in response.body.decode("utf-8")


async def test_import_report_not_found_returns_stable_error_contract() -> None:
    """Преобразует repository not-found в безопасный 404 envelope."""

    response = await get_import_candidate_report(
        import_candidate_id="candidate-missing",
        request=_build_request(),
        system_admin_service=_ImportReportFailureAdminService(
            ImportCandidateNotFoundError("Private repository detail"),
        ),  # type: ignore[arg-type]
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 404
    assert _read_error_payload(response) == {
        "code": "IMPORT_CANDIDATE_NOT_FOUND",
        "message": "Import candidate was not found.",
        "details": {"entityType": "importCandidate"},
        "traceId": "trace-import-test",
    }


async def test_import_report_integrity_failure_returns_stable_error_contract() -> None:
    """Отдаёт 409 без storage path и исходного staged-документа."""

    response = await get_import_candidate_report(
        import_candidate_id="candidate-corrupted",
        request=_build_request(),
        system_admin_service=_ImportReportFailureAdminService(
            ImportCandidateIntegrityError(),
        ),  # type: ignore[arg-type]
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    assert _read_error_payload(response) == {
        "code": "IMPORT_CANDIDATE_INTEGRITY_CHECK_FAILED",
        "message": "Import candidate integrity check failed; upload the source document again.",
        "details": {"entityType": "importCandidate"},
        "traceId": "trace-import-test",
    }


async def test_missing_import_base_version_has_distinct_conflict_code() -> None:
    """Различает legacy candidate без baseVersion от обычного stale review."""

    response = await apply_import_candidate_to_draft(
        import_candidate_id="candidate-legacy",
        request_payload=ApplyImportCandidateRequest(replaceMode="partial_replace"),
        request=_build_request(),
        system_admin_service=_ApplyFailureAdminService(
            ImportCandidateBaseVersionMissingError(),
        ),  # type: ignore[arg-type]
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    error_payload = _read_error_payload(response)
    assert error_payload["code"] == "IMPORT_CANDIDATE_BASE_VERSION_MISSING"
    assert error_payload["details"] == {"requiredField": "baseVersion"}


async def test_changed_import_base_version_has_distinct_conflict_code() -> None:
    """Возвращает retryable 409, когда draft изменился после review."""

    response = await apply_import_candidate_to_draft(
        import_candidate_id="candidate-stale",
        request_payload=ApplyImportCandidateRequest(replaceMode="partial_replace"),
        request=_build_request(),
        system_admin_service=_ApplyFailureAdminService(
            ImportCandidateBaseVersionConflictError(),
        ),  # type: ignore[arg-type]
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    error_payload = _read_error_payload(response)
    assert error_payload["code"] == "IMPORT_CANDIDATE_BASE_VERSION_CONFLICT"
    assert error_payload["details"] == {"snapshotKind": "draft"}


async def test_invalid_apply_value_error_uses_safe_generic_contract() -> None:
    """Не возвращает клиенту потенциально чувствительный текст ValueError."""

    response = await apply_import_candidate_to_draft(
        import_candidate_id="candidate-invalid",
        request_payload=ApplyImportCandidateRequest(replaceMode="partial_replace"),
        request=_build_request(),
        system_admin_service=_ApplyFailureAdminService(
            ValueError("Invalid private field /profile/contacts/0/value=secret"),
        ),  # type: ignore[arg-type]
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    error_payload = _read_error_payload(response)
    assert error_payload["code"] == "INVALID_IMPORT_CANDIDATE_APPLY_REQUEST"
    assert "secret" not in response.body.decode("utf-8")


def test_import_candidate_routes_declare_api_error_response_models() -> None:
    """Фиксирует error envelope в OpenAPI для каждого import-candidate endpoint."""

    application = FastAPI()
    application.include_router(router)
    openapi_paths = application.openapi()["paths"]
    expected_error_statuses = {
        ("/system/import-candidates", "post"): {"400", "404", "413"},
        ("/system/import-candidates/{import_candidate_id}/report", "get"): {"404", "409"},
        ("/system/import-candidates/{import_candidate_id}/compare/snapshot", "get"): {"404", "409"},
        ("/system/import-candidates/{import_candidate_id}/field-review", "get"): {"404", "409"},
        (
            "/system/import-candidates/{import_candidate_id}/compare/backup/{backup_id}",
            "get",
        ): {"404", "409"},
        (
            "/system/import-candidates/{import_candidate_id}/apply-to-draft",
            "post",
        ): {"400", "404", "409", "422"},
    }

    for (route_path, method), error_statuses in expected_error_statuses.items():
        route_responses = openapi_paths[route_path][method]["responses"]
        for error_status in error_statuses:
            response_schema = route_responses[error_status]["content"]["application/json"]["schema"]
            assert response_schema == {"$ref": "#/components/schemas/ApiErrorResponse"}
