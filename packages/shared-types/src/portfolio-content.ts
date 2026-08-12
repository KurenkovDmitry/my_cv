export type LocaleCode = "ru" | "en";

/**
 * Локализуемая строка.
 *
 * Формат намеренно простой, чтобы его можно было хранить в YAML, JSON и БД
 * без отдельного движка переводов на первом этапе.
 */
export interface LocalizedText {
  ru: string;
  en: string;
}

export interface ProfileContent {
  slug: string;
  displayName: LocalizedText;
  headline: LocalizedText;
  summary: LocalizedText;
  location: LocalizedText;
  avatarAsset: string;
  avatarAssetId?: string;
  availability?: LocalizedText;
  contacts?: ProfileContact[];
}

export interface ProfileContact {
  kind: "email" | "phone" | "github" | "telegram" | "social";
  label: string;
  value: string;
  href: string;
}

export interface EducationItem {
  id: string;
  title: LocalizedText;
  programme?: LocalizedText;
  period?: LocalizedText;
  detail?: LocalizedText;
  proofId?: string;
  assetId?: string;
  status: "draft" | "published" | "needs_review";
}

export interface ProjectLink {
  kind: "repository" | "case-study" | "demo";
  label: LocalizedText;
  href: string;
}

export interface ProjectContent {
  id: string;
  slug: string;
  featured: boolean;
  status: "active" | "archived" | "draft";
  title: LocalizedText;
  summary: LocalizedText;
  category?: "commercial" | "academic" | "hackathon";
  period?: LocalizedText;
  role?: LocalizedText;
  teamSize?: number;
  responsibilities?: LocalizedText[];
  achievements?: LocalizedText[];
  technologies: string[];
  links: ProjectLink[];
  coverAssetId?: string;
}

export interface ExperienceItem {
  id: string;
  company: LocalizedText;
  role: LocalizedText;
  period?: LocalizedText;
  description?: LocalizedText;
  highlights?: LocalizedText[];
  status: "published" | "needs_review";
}

export interface SkillGroup {
  id: string;
  title: LocalizedText;
  items: Array<string | LocalizedText>;
}

export interface SkillProof {
  id: string;
  skill: string;
  kind: "certificate" | "diploma" | "registration" | "recommendation";
  title: LocalizedText;
  level?: LocalizedText;
  issuer?: LocalizedText;
  issuedAt?: string;
  validUntil?: string;
  assetHref?: string;
  assetId?: string;
  note?: LocalizedText;
}

export interface ThemeDefinition {
  id: string;
  label: LocalizedText;
}

export interface ThemeCollection {
  active: string;
  available: ThemeDefinition[];
}

export interface LocalizationConfig {
  defaultLocale: LocaleCode;
  supportedLocales: LocaleCode[];
  autoDetectByRegion: Record<string, LocaleCode>;
}

export interface AccessibilityConfig {
  speechSynthesisEnabled: boolean;
  highContrastModeEnabled: boolean;
  reducedMotionPresetEnabled: boolean;
}

export interface SeoConfig {
    siteName: LocalizedText;
    shareTitle?: LocalizedText;
    shareDescription?: LocalizedText;
    openGraphImage: string;
  openGraphAssetId?: string;
  faviconImage?: string;
  faviconAssetId?: string;
}

export interface ContentAssetSummary {
  assetId: string;
  fileName: string;
  mediaType: string;
  fileSizeBytes: number;
  checksumSha256: string;
  publicPath: string;
  sourceKind: "upload" | "seed" | "custom_avatar" | "backup_restore";
}

export interface AnalyticsConsentContent {
  version: string;
  modalTitle: LocalizedText;
  modalBodyMarkdown: LocalizedText;
  acceptButtonLabel: LocalizedText;
  rejectButtonLabel: LocalizedText;
}

export interface LegalContent {
  analyticsConsent: AnalyticsConsentContent;
}

export type ConsentDecision = "accepted" | "rejected" | "unknown";

export type AnalyticsStorageMode =
  | "local_storage"
  | "indexed_db"
  | "session_storage"
  | "http_only_cookie"
  | "memory_only";

export interface ConsentStateSnapshot {
  version: string;
  state: ConsentDecision;
  storageMode: AnalyticsStorageMode;
  updatedAt: string;
}

export interface BackupArtifactSummary {
  backupId: string;
  backupKind: "export_bundle" | "pre_replace_backup" | "pre_rollback_backup" | "manual_backup";
  snapshotKind: "draft" | "published" | "before_replace" | "before_rollback";
  fileName: string;
  checksumSha256: string;
  contentSchemaVersion: string;
  fileSizeBytes: number;
  createdAt: string;
  createdByActor: string;
}

export interface SnapshotVersionSummary {
  revisionId: string;
  revisionSequence: number;
  snapshotKind: "draft" | "published";
  contentSchemaVersion: string;
  contentChecksumSha256: string;
  createdAt: string;
  createdByActor: string;
  sourceAction: "draft_save" | "publish" | "import_apply" | "rollback" | "baseline_migration";
  sourceRevisionId: string | null;
  sourceReference: string | null;
}

export interface ImportCandidateSummary {
  importCandidateId: string;
  parseStatus: "parsed" | "warning" | "invalid" | "failed";
  contentSchemaVersion: string;
  createdAt: string;
  createdByActor: string;
  reviewSummary: {
    replaceableSections: string[];
    warningsCount: number;
    canReplaceFully: boolean;
    sourceType?: string;
    sourceFileName?: string;
    detectedLayout?: "chronological" | "functional" | "combination" | "academic" | "two_column" | "unstructured" | null;
    detectedSections?: string[];
  };
}

export interface ImportReportIssue {
  code: string;
  message: string;
  path?: string | null;
  details: Record<string, unknown>;
}

export interface ImportReportFieldConfidence {
  path: string;
  score: number;
  basis: string;
}

export interface ImportReportProvenance {
  path: string;
  sourceKind: string;
  sourceSection: string;
  sourceReference: string;
}

export interface ImportReportComparison {
  path: string;
  changeKind: string;
  current: unknown;
  imported: unknown;
  applied?: unknown;
  decision: "keep_current" | "replace" | "merge" | "skip";
  status: "pending" | "resolved" | "applied" | string;
  confidence: number;
  provenance?: Record<string, unknown> | null;
}

export interface ImportReport {
  reportVersion: string;
  reportId: string;
  source: {
    fileName: string;
    format: string;
    digestSha256: string;
    protectedReference: string;
  };
  baseVersion: string | null;
  detectedLayout: string;
  detectedSections: string[];
  foundSections: string[];
  missingFields: ImportReportIssue[];
  conflicts: ImportReportIssue[];
  confidence: {
    overall: number;
    fields: ImportReportFieldConfidence[];
  };
  provenance: ImportReportProvenance[];
  comparisons: ImportReportComparison[];
  warnings: ImportReportIssue[];
  validationErrors: ImportReportIssue[];
  status?: string | null;
  resultVersion?: string | null;
}

export type ImportApplyMode = "full_replace" | "partial_replace" | "field_replace";

export interface ImportCandidateFieldReview {
  path: string;
  section: string;
  label: string;
  operation: "set" | "remove";
  changeKind: "added" | "changed" | "removed";
  hasCurrentValue: boolean;
  hasCandidateValue: boolean;
  currentValue: unknown;
  candidateValue: unknown;
  canMerge: boolean;
}

export interface ContentDiffSummary {
  changedPathsCount: number;
  sectionsChangedCount: number;
}

export interface ContentDiffSnapshot {
  leftLabel: string;
  rightLabel: string;
  changedPaths: string[];
  sections: string[];
  summary: ContentDiffSummary;
}

export interface AnalyticsSeriesPoint {
  label: string;
  value: number;
  blockedValue?: number;
}

export interface AnalyticsSectionTotal {
  key: string;
  label: LocalizedText;
  total: number;
}

export interface AnalyticsActionTotal {
  key: string;
  label: LocalizedText;
  total: number;
}

export interface AnalyticsDashboardSnapshot {
  sourceKind: "postgres" | "memory_fallback" | "preview_fallback";
  sessionsLast7Days: AnalyticsSeriesPoint[];
  viewsLast7Days: AnalyticsSeriesPoint[];
  clicksLast7Days: AnalyticsSeriesPoint[];
  topSections: AnalyticsSectionTotal[];
  topActions: AnalyticsActionTotal[];
  allTimeTotals: {
    sessions: number;
    sectionViews: number;
    sectionClicks: number;
  };
}

export interface RuntimeHealthSnapshot {
  sourceKind: string;
  updatedAt: string;
  services: {
    api: "ok" | "degraded" | "failed";
    postgres: "ok" | "degraded" | "failed";
    redis: "ok" | "degraded" | "failed";
  };
  diskFreeMb: number;
  memoryPressure: "low" | "medium" | "high";
  grafanaEnabled: boolean;
}

export interface AdminContentStateSnapshot {
  stateKey: string;
  sourceMetadata: Record<string, unknown>;
  lastImportStatus: string;
  lastImportedAt: string | null;
  pendingImportCandidateId: string | null;
  currentBackupArtifactId: string | null;
  updatedAt: string;
}

export interface AdminAuditLogEntry {
  logId: string;
  occurredAt: string;
  actorLogin: string | null;
  actionCode: string;
  entityType: string;
  entityKey: string | null;
  resultCode: string;
}

export interface AnalyticsSessionEventPayload {
  entryRouteKey: string;
  localeCode: LocaleCode;
  consentState: "accepted";
  storageMode: AnalyticsStorageMode;
  sessionNonce: string;
  occurredAt: string;
}

export interface AnalyticsSectionViewEventPayload {
  routeKey: string;
  sectionKey: string;
  localeCode: LocaleCode;
  viewSource: "ssr_render" | "viewport_visible" | "rehydrated_visible";
  sessionNonce: string;
  occurredAt: string;
}

export interface AnalyticsSectionClickEventPayload {
  routeKey: string;
  sectionKey: string;
  actionKey: string;
  localeCode: LocaleCode;
  sessionNonce: string;
  occurredAt: string;
}

export interface AnalyticsEventIngestResult {
  status: "accepted" | "blocked" | "deduplicated";
  blockedReason?: string;
}

/**
 * Переносимый формат контента сайта.
 */
export interface PortfolioContent {
  version: "portfolio.v1";
  draft: boolean;
  needsManualReview: boolean;
  contentAssetsVersion?: 1;
  profile: ProfileContent;
  education: EducationItem[];
  projects: ProjectContent[];
  experience: ExperienceItem[];
  skills: {
    focusAreas: string[];
    groups?: SkillGroup[];
    proofs?: SkillProof[];
    proofNote?: LocalizedText;
  };
  themes: ThemeCollection;
  localization: LocalizationConfig;
  accessibility: AccessibilityConfig;
  legal: LegalContent;
  seo: SeoConfig;
}
