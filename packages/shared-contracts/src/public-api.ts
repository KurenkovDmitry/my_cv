import type {
  AnalyticsDashboardSnapshot,
  AnalyticsEventIngestResult,
  AnalyticsSectionClickEventPayload,
  AnalyticsSectionViewEventPayload,
  AnalyticsSessionEventPayload,
  AdminAuditLogEntry,
  AdminContentStateSnapshot,
  BackupArtifactSummary,
  ContentDiffSnapshot,
  ContentAssetSummary,
  ImportApplyMode,
  ImportCandidateFieldReview,
  ImportCandidateSummary,
  ImportReport,
  PortfolioContent,
  RuntimeHealthSnapshot,
  SnapshotVersionSummary,
} from "@portfolio/shared-types";

/**
 * Контракты первого публичного API.
 *
 * Сейчас они используются как общая договорённость между frontend и backend-скелетом.
 */
export interface PublicPortfolioResponse {
  snapshotKind: "published" | "draft";
  contentSchemaVersion: PortfolioContent["version"];
  contentChecksumSha256: string;
  updatedAt: string;
  payload: PortfolioContent;
}

export interface ProjectListResponse {
  items: PortfolioContent["projects"];
  total: number;
}

export interface AdminExportResponse {
  version: PortfolioContent["version"];
  payload: PortfolioContent;
}

export interface DraftSnapshotUpsertRequest {
  payload: PortfolioContent;
}

export interface ContentAssetListResponse {
  items: ContentAssetSummary[];
}

export interface AdminLoginRequest {
  login: string;
  password: string;
}

export interface AdminSessionResponse {
  login: string;
  csrfToken: string;
  expiresAt: string;
}

export interface AdminPublishResponse {
  snapshot: PublicPortfolioResponse;
  backup: BackupArtifactSummary | null;
}

export interface SnapshotVersionListResponse {
  items: SnapshotVersionSummary[];
  nextBeforeSequence: number | null;
}

export interface SnapshotRollbackRequest {
  expectedDraftChecksumSha256: string;
}

export interface AdminSnapshotRollbackResponse {
  snapshot: PublicPortfolioResponse;
  sourceVersion: SnapshotVersionSummary;
  backup: BackupArtifactSummary | null;
}

export interface AdminContentStateResponse {
  snapshot: AdminContentStateSnapshot;
}

export interface AnalyticsSummaryResponse {
  snapshot: AnalyticsDashboardSnapshot;
}

export interface AnalyticsEventIngestResponse {
  result: AnalyticsEventIngestResult;
}

export interface AnalyticsSessionIngestRequest {
  event: AnalyticsSessionEventPayload;
}

export interface AnalyticsSectionViewIngestRequest {
  event: AnalyticsSectionViewEventPayload;
}

export interface AnalyticsSectionClickIngestRequest {
  event: AnalyticsSectionClickEventPayload;
}

export interface BackupArtifactListResponse {
  items: BackupArtifactSummary[];
}

export interface CreateBackupArtifactRequest {
  snapshotKind: "draft" | "published";
  backupKind: "export_bundle" | "manual_backup";
}

export interface BackupArtifactMutationResponse {
  item: BackupArtifactSummary;
}

export interface ImportCandidateListResponse {
  items: ImportCandidateSummary[];
}

export interface ImportCandidateMutationResponse {
  item: ImportCandidateSummary;
}

export interface ImportCandidateFieldReviewResponse {
  item: ImportCandidateSummary;
  fields: ImportCandidateFieldReview[];
}

export interface ImportCandidateReportResponse {
  item: ImportCandidateSummary;
  report: ImportReport;
}

export interface ImportCandidateFieldPatch {
  path: string;
  operation: "set" | "remove" | "merge";
  value?: unknown;
}

export interface ImportCandidateFieldDecision {
  path: string;
  decision: "keep_current" | "replace" | "merge" | "skip";
}

export interface ImportCandidateApplyRequest {
  replaceMode: ImportApplyMode;
  sections: string[];
  fields: ImportCandidateFieldPatch[];
  fieldDecisions: ImportCandidateFieldDecision[];
}

export interface ImportCandidateApplyResponse {
  snapshot: PublicPortfolioResponse;
  backup: BackupArtifactSummary | null;
  item: ImportCandidateSummary;
  replaceMode: ImportApplyMode;
  appliedSections: string[];
  appliedFields: string[];
  reportId: string;
  resultVersion: string;
  requestId: string | null;
}

export interface ContentDiffResponse {
  diff: ContentDiffSnapshot;
}

export interface RuntimeHealthResponse {
  snapshot: RuntimeHealthSnapshot;
}

export interface AuditLogListResponse {
  items: AdminAuditLogEntry[];
}
