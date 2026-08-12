import { frontendEnvConfig } from "@portfolio/shared-config";
import type {
  AdminContentStateResponse,
  AdminPublishResponse,
  AdminSnapshotRollbackResponse,
  AnalyticsSummaryResponse,
  AuditLogListResponse,
  BackupArtifactListResponse,
  BackupArtifactMutationResponse,
  ContentDiffResponse,
  ContentAssetListResponse,
  CreateBackupArtifactRequest,
  DraftSnapshotUpsertRequest,
  ImportCandidateApplyRequest,
  ImportCandidateApplyResponse,
  ImportCandidateFieldReviewResponse,
  ImportCandidateListResponse,
  ImportCandidateMutationResponse,
  ImportCandidateReportResponse,
  PublicPortfolioResponse,
  RuntimeHealthResponse,
  SnapshotRollbackRequest,
  SnapshotVersionListResponse,
} from "@portfolio/shared-contracts";
import type { ContentAssetSummary } from "@portfolio/shared-types";
import { requestAdminJson } from "./admin-auth-http-client";

/**
 * Собирает все admin dashboard payload в одном месте.
 */
export async function fetchAdminDashboardData(signal?: AbortSignal) {
  const [
    portfolioResponse,
    analyticsResponse,
    contentStateResponse,
    snapshotVersionResponse,
    backupResponse,
    importCandidateResponse,
    runtimeHealthResponse,
    auditLogResponse,
  ] = await Promise.all([
    requestAdminJson<PublicPortfolioResponse>(
      `${frontendEnvConfig.adminApiBaseUrl}/content/snapshot?kind=draft`,
      { method: "GET" },
      signal,
    ),
    requestAdminJson<AnalyticsSummaryResponse>(
      `${frontendEnvConfig.adminApiBaseUrl}/analytics/summary`,
      { method: "GET" },
      signal,
    ),
    requestAdminJson<AdminContentStateResponse>(
      `${frontendEnvConfig.adminApiBaseUrl}/system/content-state`,
      { method: "GET" },
      signal,
    ),
    fetchSnapshotVersions(undefined, signal),
    requestAdminJson<BackupArtifactListResponse>(
      `${frontendEnvConfig.adminApiBaseUrl}/system/backups`,
      { method: "GET" },
      signal,
    ),
    requestAdminJson<ImportCandidateListResponse>(
      `${frontendEnvConfig.adminApiBaseUrl}/system/import-candidates`,
      { method: "GET" },
      signal,
    ),
    requestAdminJson<RuntimeHealthResponse>(
      `${frontendEnvConfig.adminApiBaseUrl}/system/runtime-health`,
      { method: "GET" },
      signal,
    ),
    requestAdminJson<AuditLogListResponse>(
      `${frontendEnvConfig.adminApiBaseUrl}/system/audit-log`,
      { method: "GET" },
      signal,
    ),
  ]);

  return {
    portfolioResponse,
    analyticsResponse,
    contentStateResponse,
    snapshotVersionResponse,
    backupResponse,
    importCandidateResponse,
    runtimeHealthResponse,
    auditLogResponse,
  };
}

export async function saveDraftSnapshot(requestPayload: DraftSnapshotUpsertRequest) {
  return requestAdminJson<PublicPortfolioResponse>(`${frontendEnvConfig.adminApiBaseUrl}/content/draft`, {
    method: "PUT",
    body: JSON.stringify(requestPayload),
  });
}

export async function publishDraftSnapshot() {
  return requestAdminJson<AdminPublishResponse>(`${frontendEnvConfig.adminApiBaseUrl}/content/publish`, {
    method: "POST",
  });
}

/** Возвращает cursor-страницу неизменяемой истории контента. */
export async function fetchSnapshotVersions(
  beforeSequence?: number,
  signal?: AbortSignal,
): Promise<SnapshotVersionListResponse> {
  const query = new URLSearchParams({ limit: "50" });
  if (beforeSequence !== undefined) {
    query.set("beforeSequence", String(beforeSequence));
  }
  return requestAdminJson<SnapshotVersionListResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/content/versions?${query.toString()}`,
    { method: "GET" },
    signal,
  );
}

/** Восстанавливает выбранную версию как новый draft с optimistic concurrency. */
export async function rollbackSnapshotVersion(
  revisionId: string,
  requestPayload: SnapshotRollbackRequest,
): Promise<AdminSnapshotRollbackResponse> {
  return requestAdminJson<AdminSnapshotRollbackResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/content/versions/${encodeURIComponent(revisionId)}/rollback`,
    {
      method: "POST",
      body: JSON.stringify(requestPayload),
    },
  );
}

/** Загружает подтверждение или изображение в защищённое файловое хранилище. */
export async function uploadContentAsset(file: File): Promise<ContentAssetSummary> {
  const formData = new FormData();
  formData.append("file", file);

  return requestAdminJson<ContentAssetSummary>(`${frontendEnvConfig.adminApiBaseUrl}/content/assets`, {
    method: "POST",
    body: formData,
  });
}

/** Возвращает реестр файлов для повторного прикрепления и обслуживания. */
export async function fetchContentAssets(signal?: AbortSignal): Promise<ContentAssetSummary[]> {
  const response = await requestAdminJson<ContentAssetListResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/content/assets`,
    { method: "GET" },
    signal,
  );
  return response.items;
}

/** Удаляет один точный asset после подтверждения пользователя в UI. */
export async function deleteContentAsset(assetId: string): Promise<ContentAssetSummary> {
  return requestAdminJson<ContentAssetSummary>(
    `${frontendEnvConfig.adminApiBaseUrl}/content/assets/${encodeURIComponent(assetId)}`,
    { method: "DELETE" },
  );
}

export async function createBackupArtifact(requestPayload: CreateBackupArtifactRequest) {
  return requestAdminJson<BackupArtifactMutationResponse>(`${frontendEnvConfig.adminApiBaseUrl}/system/backups`, {
    method: "POST",
    body: JSON.stringify(requestPayload),
  });
}

export async function deleteBackupArtifact(backupId: string) {
  return requestAdminJson<BackupArtifactMutationResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/system/backups/${backupId}`,
    {
      method: "DELETE",
    },
  );
}

export function getBackupDownloadUrl(backupId: string): string {
  return `${frontendEnvConfig.adminApiBaseUrl}/system/backups/${backupId}/download`;
}

export async function compareBackupToSnapshot(
  backupId: string,
  snapshotKind: "draft" | "published" = "draft",
) {
  return requestAdminJson<ContentDiffResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/system/backups/${backupId}/compare/snapshot?snapshotKind=${snapshotKind}`,
    { method: "GET" },
  );
}

export async function compareBackupToBackup(leftBackupId: string, rightBackupId: string) {
  return requestAdminJson<ContentDiffResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/system/backups/${leftBackupId}/compare/backup/${rightBackupId}`,
    { method: "GET" },
  );
}

export async function uploadImportCandidate(file: File) {
  const formData = new FormData();
  formData.append("file", file);

  return requestAdminJson<ImportCandidateMutationResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/system/import-candidates`,
    {
      method: "POST",
      body: formData,
    },
  );
}

export async function compareImportCandidateToSnapshot(
  importCandidateId: string,
  snapshotKind: "draft" | "published" = "draft",
) {
  return requestAdminJson<ContentDiffResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/system/import-candidates/${importCandidateId}/compare/snapshot?snapshotKind=${snapshotKind}`,
    { method: "GET" },
  );
}

export async function compareImportCandidateToBackup(importCandidateId: string, backupId: string) {
  return requestAdminJson<ContentDiffResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/system/import-candidates/${importCandidateId}/compare/backup/${backupId}`,
    { method: "GET" },
  );
}

export async function getImportCandidateFieldReview(importCandidateId: string) {
  return requestAdminJson<ImportCandidateFieldReviewResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/system/import-candidates/${importCandidateId}/field-review`,
    { method: "GET" },
  );
}

/** Лениво загружает полный защищённый Import Report выбранного candidate. */
export async function getImportCandidateReport(importCandidateId: string) {
  return requestAdminJson<ImportCandidateReportResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/system/import-candidates/${encodeURIComponent(importCandidateId)}/report`,
    { method: "GET" },
  );
}

export async function applyImportCandidateToDraft(
  importCandidateId: string,
  requestPayload: ImportCandidateApplyRequest,
) {
  return requestAdminJson<ImportCandidateApplyResponse>(
    `${frontendEnvConfig.adminApiBaseUrl}/system/import-candidates/${importCandidateId}/apply-to-draft`,
    {
      method: "POST",
      body: JSON.stringify(requestPayload),
    },
  );
}
