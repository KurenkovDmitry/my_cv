import { ChangeEvent, FormEvent, startTransition, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import {
  adminAuditLogPreview,
  adminContentStatePreview,
  analyticsDashboardPreview,
  backupArtifactsPreview,
  importCandidatesPreview,
  portfolioPreviewContent,
  runtimeHealthPreview,
} from "@portfolio/shared-config";
import type { AdminLoginRequest, AdminSessionResponse } from "@portfolio/shared-contracts";
import type {
  AdminAuditLogEntry,
  AdminContentStateSnapshot,
  AnalyticsDashboardSnapshot,
  AnalyticsSeriesPoint,
  BackupArtifactSummary,
  ContentAssetSummary,
  ContentDiffSnapshot,
  ImportApplyMode,
  ImportCandidateFieldReview,
  ImportCandidateSummary,
  ImportReport,
  PortfolioContent,
  RuntimeHealthSnapshot,
  SnapshotVersionSummary,
} from "@portfolio/shared-types";
import {
  applyImportCandidateToDraft,
  compareBackupToBackup,
  compareBackupToSnapshot,
  compareImportCandidateToBackup,
  compareImportCandidateToSnapshot,
  createBackupArtifact,
  deleteBackupArtifact,
  deleteContentAsset,
  fetchAdminDashboardData,
  fetchContentAssets,
  fetchSnapshotVersions,
  getBackupDownloadUrl,
  getImportCandidateFieldReview,
  getImportCandidateReport,
  publishDraftSnapshot,
  rollbackSnapshotVersion,
  saveDraftSnapshot,
  uploadContentAsset,
  uploadImportCandidate,
} from "./admin-dashboard-http-client";
import {
  ADMIN_AUTH_EXPIRED_EVENT,
  AdminUnauthorizedError,
  fetchCurrentAdminSession,
  loginToAdminPanel,
  logoutFromAdminPanel,
} from "./admin-auth-http-client";
import { PortfolioContentEditor } from "./portfolio-content-editor";
import {
  createCandidateFieldDrafts,
  findSensitiveImportFieldPaths,
  reconcileCandidateSectionSelections,
  type CandidateFieldDraft,
} from "./import-review-state";

type DashboardSourceKind = "live_api" | "preview_fallback";

const SEEDED_PROOF_ASSET_IDS: Record<string, string> = {
  "certificate-api-advanced": "b4e9d13a6ae57263ee6b3ca8dd2020b3",
  "certificate-docker-intermediate": "4c10e2659d4679cbae13d7b76c5453f9",
  "certificate-git-intermediate": "6f8adacfff063deee47a280697dd9106",
  "certificate-javascript-intermediate": "ff43482301dea9a0fa9a77a1d4125abd",
  "certificate-postgresql-intermediate": "f04d7ef2663f6f141d9d352e8fa4bb7c",
  "vk-technopark-web-diploma": "f2c55f2afcbe9d11b7de2aec3d13fc48",
};
const SEEDED_PROFILE_ASSET_ID = "e6b61031e7c24de94cfb70f4b645c989";
const LEGACY_INVALID_SOCIAL_PREVIEW_ASSET_ID = "5a12d533e165b0e81a4ab7f3d35ef58";
const SEEDED_SOCIAL_PREVIEW_ASSET_ID = "5a12d533e165b0e81a4ab7f3d35ef58a";
const SEEDED_FAVICON_ASSET_ID = "2de32610b8a3807476da3c26635ed06d";
const IMPORT_REPORT_VISIBLE_ITEM_LIMIT = 250;

/** Добавляет asset id исходным документам старого snapshot без изменения их текста. */
function migrateSeededAssetReferences(content: PortfolioContent): PortfolioContent {
  const migratedContent = structuredClone(content);
  if (content.contentAssetsVersion !== 1) {
    migratedContent.contentAssetsVersion = 1;
    migratedContent.profile.avatarAssetId ??= SEEDED_PROFILE_ASSET_ID;
    migratedContent.seo.openGraphAssetId ??= SEEDED_PROFILE_ASSET_ID;
    for (const proofItem of migratedContent.skills.proofs ?? []) {
      proofItem.assetId ??= SEEDED_PROOF_ASSET_IDS[proofItem.id];
    }
  }
  migratedContent.seo.shareTitle ??= {
    ru: "Дмитрий Куренков — системный аналитик",
    en: "Dmitry Kurenkov — System Analyst",
  };
  migratedContent.seo.shareDescription ??= {
    ru: "Highload-архитектура, интеграции, модели данных, backend-системы и продуктовые интерфейсы.",
    en: "High-load architecture, integrations, data models, backend systems, and product interfaces.",
  };
  if (
    !migratedContent.seo.openGraphAssetId ||
    migratedContent.seo.openGraphAssetId === SEEDED_PROFILE_ASSET_ID ||
    migratedContent.seo.openGraphAssetId === LEGACY_INVALID_SOCIAL_PREVIEW_ASSET_ID
  ) {
    migratedContent.seo.openGraphAssetId = SEEDED_SOCIAL_PREVIEW_ASSET_ID;
    migratedContent.seo.openGraphImage = "/media/social-preview-v1.png";
  }
  if (!migratedContent.seo.faviconAssetId || migratedContent.seo.faviconAssetId === SEEDED_PROFILE_ASSET_ID) {
    migratedContent.seo.faviconAssetId = SEEDED_FAVICON_ASSET_ID;
    migratedContent.seo.faviconImage = "/media/favicon-blueprint-animated.svg";
  }
  return migratedContent;
}

function formatDateTime(value: string): string {
  return new Intl.DateTimeFormat("ru-RU", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  }).format(new Date(value));
}

function formatBytes(value: number): string {
  if (value < 1024) {
    return `${value} B`;
  }

  if (value < 1024 ** 2) {
    return `${(value / 1024).toFixed(1)} KB`;
  }

  return `${(value / 1024 ** 2).toFixed(1)} MB`;
}

function getSeriesMaxValue(series: AnalyticsSeriesPoint[]): number {
  return Math.max(
    1,
    ...series.map((point) => Math.max(point.value, point.blockedValue ?? 0)),
  );
}

function pickStringArray(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((entry): entry is string => typeof entry === "string") : [];
}

function formatReviewValue(value: unknown): string {
  if (typeof value === "string") {
    return value;
  }
  if (value === undefined) {
    return "";
  }
  return JSON.stringify(value, null, 2) ?? "";
}

function getSafeAdminReturnTo(): string | null {
  const returnTo = new URLSearchParams(window.location.search).get("returnTo");
  return returnTo?.startsWith("/grafana/") ? returnTo : null;
}

/**
 * Административная панель полного жизненного цикла портфолио.
 *
 * Объединяет полный редактор snapshot, управляемые файлы, preview, аналитику,
 * import control version, переносимые backup, service-state, health и audit log.
 */
export function App() {
  const [adminSession, setAdminSession] = useState<AdminSessionResponse | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [isAuthResolved, setIsAuthResolved] = useState(false);
  const [isAuthenticating, setIsAuthenticating] = useState(false);
  const [loginRequest, setLoginRequest] = useState<AdminLoginRequest>({
    login: "admin",
    password: "",
  });
  const [draftContent, setDraftContent] = useState<PortfolioContent>(() =>
    structuredClone(portfolioPreviewContent),
  );
  const [previewLocale, setPreviewLocale] = useState<"ru" | "en">("ru");
  const [dashboardSource, setDashboardSource] = useState<DashboardSourceKind>("preview_fallback");
  const [dashboardLoadError, setDashboardLoadError] = useState<string | null>(null);
  const [analyticsSnapshot, setAnalyticsSnapshot] = useState<AnalyticsDashboardSnapshot>(analyticsDashboardPreview);
  const [contentState, setContentState] = useState<AdminContentStateSnapshot>(adminContentStatePreview);
  const [backupArtifacts, setBackupArtifacts] = useState<BackupArtifactSummary[]>(backupArtifactsPreview);
  const [snapshotVersions, setSnapshotVersions] = useState<SnapshotVersionSummary[]>([]);
  const [nextVersionBeforeSequence, setNextVersionBeforeSequence] = useState<number | null>(null);
  const [draftChecksumSha256, setDraftChecksumSha256] = useState<string | null>(null);
  const [importCandidates, setImportCandidates] = useState<ImportCandidateSummary[]>(importCandidatesPreview);
  const [runtimeHealth, setRuntimeHealth] = useState<RuntimeHealthSnapshot>(runtimeHealthPreview);
  const [auditLogs, setAuditLogs] = useState<AdminAuditLogEntry[]>(adminAuditLogPreview);
  const [contentAssets, setContentAssets] = useState<ContentAssetSummary[]>([]);
  const [contentAssetsLoadError, setContentAssetsLoadError] = useState<string | null>(null);
  const [candidateSelections, setCandidateSelections] = useState<Record<string, string[]>>({});
  const [candidateFieldReviews, setCandidateFieldReviews] = useState<Record<string, ImportCandidateFieldReview[]>>({});
  const [candidateFieldDrafts, setCandidateFieldDrafts] = useState<Record<string, Record<string, CandidateFieldDraft>>>({});
  const [candidateReports, setCandidateReports] = useState<Record<string, ImportReport>>({});
  const [currentDiff, setCurrentDiff] = useState<ContentDiffSnapshot | null>(null);
  const [mutationFeedback, setMutationFeedback] = useState<string | null>(null);
  const [isSavingDraft, setIsSavingDraft] = useState(false);
  const [isPublishingDraft, setIsPublishingDraft] = useState(false);
  const [isCreatingDraftBackup, setIsCreatingDraftBackup] = useState(false);
  const [isUploadingImportCandidate, setIsUploadingImportCandidate] = useState(false);
  const [busyBackupId, setBusyBackupId] = useState<string | null>(null);
  const [busyRevisionId, setBusyRevisionId] = useState<string | null>(null);
  const [busyDiffKey, setBusyDiffKey] = useState<string | null>(null);
  const [busyImportActionKey, setBusyImportActionKey] = useState<string | null>(null);
  const [busyFieldReviewId, setBusyFieldReviewId] = useState<string | null>(null);
  const [busyImportReportId, setBusyImportReportId] = useState<string | null>(null);
  const hasLocalDraftChangesRef = useRef(false);

  const deferredDraftContent = useDeferredValue(draftContent);
  const consentContent = deferredDraftContent.legal.analyticsConsent;

  const exportFileName = useMemo(() => {
    const dateStamp = new Date().toISOString().slice(0, 10);
    return `portfolio-draft-${dateStamp}.json`;
  }, []);

  const sessionSeriesMax = useMemo(
    () => getSeriesMaxValue(analyticsSnapshot.sessionsLast7Days),
    [analyticsSnapshot.sessionsLast7Days],
  );
  const viewSeriesMax = useMemo(
    () => getSeriesMaxValue(analyticsSnapshot.viewsLast7Days),
    [analyticsSnapshot.viewsLast7Days],
  );
  const clickSeriesMax = useMemo(
    () => getSeriesMaxValue(analyticsSnapshot.clicksLast7Days),
    [analyticsSnapshot.clicksLast7Days],
  );
  const analyticsIsReliable = analyticsSnapshot.sourceKind === "postgres";

  const applyDashboardData = ({
    portfolioResponse,
    analyticsResponse,
    contentStateResponse,
    snapshotVersionResponse,
    backupResponse,
    importCandidateResponse,
    runtimeHealthResponse,
    auditLogResponse,
  }: Awaited<ReturnType<typeof fetchAdminDashboardData>>) => {
    if (!hasLocalDraftChangesRef.current) {
      const migratedContent = migrateSeededAssetReferences(portfolioResponse.payload);
      if (JSON.stringify(migratedContent) !== JSON.stringify(portfolioResponse.payload)) {
        hasLocalDraftChangesRef.current = true;
      }
      setDraftContent(migratedContent);
    }
    setDraftChecksumSha256(portfolioResponse.contentChecksumSha256);

    setAnalyticsSnapshot(analyticsResponse.snapshot);
    setContentState(contentStateResponse.snapshot);
    setSnapshotVersions(snapshotVersionResponse.items);
    setNextVersionBeforeSequence(snapshotVersionResponse.nextBeforeSequence);
    setBackupArtifacts(backupResponse.items);
    setImportCandidates(importCandidateResponse.items);
    setCandidateSelections((currentSelections) =>
      reconcileCandidateSectionSelections(currentSelections, importCandidateResponse.items),
    );
    setRuntimeHealth(runtimeHealthResponse.snapshot);
    setAuditLogs(auditLogResponse.items);
    setDashboardSource("live_api");
    setDashboardLoadError(null);
  };

  const loadDashboardData = async (signal?: AbortSignal) => {
    const dashboardData = await fetchAdminDashboardData(signal);
    applyDashboardData(dashboardData);
  };

  /** Загружает файловый реестр независимо от остальных виджетов dashboard. */
  const loadContentAssetData = async (signal?: AbortSignal) => {
    try {
      const assetItems = await fetchContentAssets(signal);
      if (signal?.aborted) return;
      setContentAssets(assetItems);
      setContentAssetsLoadError(null);
    } catch (error) {
      if (signal?.aborted) return;
      setContentAssetsLoadError(
        error instanceof Error ? error.message : "Не удалось загрузить изображения и файлы.",
      );
      if (error instanceof AdminUnauthorizedError) throw error;
    }
  };

  /** Один сбой dashboard не должен скрывать доступные изображения в редакторе. */
  const loadAuthenticatedData = async (signal?: AbortSignal) => {
    const [dashboardResult, contentAssetsResult] = await Promise.allSettled([
      loadDashboardData(signal),
      loadContentAssetData(signal),
    ]);

    if (dashboardResult.status === "rejected") throw dashboardResult.reason;
    if (contentAssetsResult.status === "rejected") throw contentAssetsResult.reason;
  };

  useEffect(() => {
    const abortController = new AbortController();

    void (async () => {
      try {
        const currentAdminSession = await fetchCurrentAdminSession(abortController.signal);
        if (abortController.signal.aborted) {
          return;
        }

        setAdminSession(currentAdminSession);
        await loadAuthenticatedData(abortController.signal);
        const returnTo = getSafeAdminReturnTo();
        if (returnTo) {
          window.location.replace(returnTo);
        }
      } catch (error) {
        if (abortController.signal.aborted) {
          return;
        }

        if (error instanceof AdminUnauthorizedError) {
          setAdminSession(null);
          setAuthError(null);
          setIsAuthResolved(true);
          return;
        }

        setDashboardSource("preview_fallback");
        setDashboardLoadError(error instanceof Error ? error.message : "Unknown admin dashboard loading error.");
      } finally {
        if (!abortController.signal.aborted) {
          setIsAuthResolved(true);
        }
      }
    })();

    return () => abortController.abort();
  }, []);

  useEffect(() => {
    const handleAuthExpired = () => {
      setAdminSession(null);
      setAuthError("Сессия администратора истекла. Войдите повторно.");
      setIsAuthResolved(true);
    };

    window.addEventListener(ADMIN_AUTH_EXPIRED_EVENT, handleAuthExpired);
    return () => window.removeEventListener(ADMIN_AUTH_EXPIRED_EVENT, handleAuthExpired);
  }, []);

  const handleAdminLogin = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();

    try {
      setIsAuthenticating(true);
      setAuthError(null);
      const nextAdminSession = await loginToAdminPanel(loginRequest);
      setAdminSession(nextAdminSession);
      await loadAuthenticatedData();
      const returnTo = getSafeAdminReturnTo();
      if (returnTo) {
        window.location.assign(returnTo);
      }
    } catch (error) {
      if (error instanceof AdminUnauthorizedError) {
        setAuthError("Логин или пароль администратора неверны.");
      } else {
        setAuthError(error instanceof Error ? error.message : "Не удалось выполнить вход в админку.");
      }
    } finally {
      setIsAuthenticating(false);
      setIsAuthResolved(true);
    }
  };

  const handleAdminLogout = async () => {
    try {
      await logoutFromAdminPanel();
    } finally {
      setAdminSession(null);
      setContentAssets([]);
      setContentAssetsLoadError(null);
      setLoginRequest((currentRequest) => ({
        ...currentRequest,
        password: "",
      }));
    }
  };

  /** Принимает любую типобезопасную версию полного snapshot из универсального редактора. */
  const handleDraftContentChange = (nextContent: PortfolioContent) => {
    hasLocalDraftChangesRef.current = true;
    startTransition(() => {
      setDraftContent(nextContent);
    });
  };

  /** Загружает управляемый файл и немедленно добавляет его в локальный реестр формы. */
  const handleContentAssetUpload = async (file: File): Promise<ContentAssetSummary> => {
    const uploadedAsset = await uploadContentAsset(file);
    setContentAssets((currentAssets) => [
      ...currentAssets.filter((assetItem) => assetItem.assetId !== uploadedAsset.assetId),
      uploadedAsset,
    ]);
    setMutationFeedback(`Файл ${uploadedAsset.fileName} загружен. Сохраните draft после прикрепления.`);
    return uploadedAsset;
  };

  /** Удаляет только неиспользуемый файл; проверка ссылок выполняется редактором до вызова. */
  const handleContentAssetDelete = async (assetId: string): Promise<void> => {
    const deletedAsset = await deleteContentAsset(assetId);
    setContentAssets((currentAssets) => currentAssets.filter((assetItem) => assetItem.assetId !== assetId));
    setMutationFeedback(`Файл ${deletedAsset.fileName} удалён из управляемого storage.`);
  };

  const handleDraftImport = async (event: ChangeEvent<HTMLInputElement>) => {
    const importFile = event.target.files?.[0];

    if (!importFile) {
      return;
    }

    const fileText = await importFile.text();
    const importedDraft = JSON.parse(fileText) as PortfolioContent;
    hasLocalDraftChangesRef.current = true;

    startTransition(() => {
      setDraftContent(importedDraft);
    });
    setMutationFeedback("Локальный draft загружен в форму. Чтобы он попал в backend snapshot, сохраните его.");

    event.target.value = "";
  };

  const handleImportCandidateUpload = async (event: ChangeEvent<HTMLInputElement>) => {
    const importFile = event.target.files?.[0];

    if (!importFile) {
      return;
    }

    try {
      setIsUploadingImportCandidate(true);
      setMutationFeedback(null);
      const uploadResponse = await uploadImportCandidate(importFile);
      await loadDashboardData();
      setMutationFeedback(`Импорт-кандидат ${uploadResponse.item.importCandidateId} загружен на review.`);
    } catch (error) {
      setMutationFeedback(
        error instanceof Error ? error.message : "Не удалось загрузить import candidate.",
      );
    } finally {
      setIsUploadingImportCandidate(false);
      event.target.value = "";
    }
  };

  const handleDraftExport = () => {
    const fileBlob = new Blob([JSON.stringify(draftContent, null, 2)], {
      type: "application/json",
    });
    const objectUrl = URL.createObjectURL(fileBlob);
    const downloadLink = document.createElement("a");
    downloadLink.href = objectUrl;
    downloadLink.download = exportFileName;
    downloadLink.click();
    URL.revokeObjectURL(objectUrl);
  };

  const persistCurrentDraft = async () => {
    const savedDraftResponse = await saveDraftSnapshot({
      payload: draftContent,
    });
    hasLocalDraftChangesRef.current = false;
    setDraftContent(savedDraftResponse.payload);
    setDraftChecksumSha256(savedDraftResponse.contentChecksumSha256);
    return savedDraftResponse;
  };

  const handleDraftSave = async () => {
    try {
      setIsSavingDraft(true);
      setMutationFeedback(null);
      await persistCurrentDraft();
      await loadDashboardData();
      setMutationFeedback("Draft snapshot сохранен в backend.");
    } catch (error) {
      setMutationFeedback(error instanceof Error ? error.message : "Не удалось сохранить draft snapshot.");
    } finally {
      setIsSavingDraft(false);
    }
  };

  const handleDraftPublish = async () => {
    try {
      setIsPublishingDraft(true);
      setMutationFeedback(null);

      if (hasLocalDraftChangesRef.current) {
        await persistCurrentDraft();
      }

      const publishResponse = await publishDraftSnapshot();
      hasLocalDraftChangesRef.current = false;
      await loadDashboardData();
      setMutationFeedback(
        publishResponse.backup
          ? `Published snapshot обновлен, а предыдущая версия сохранена в backup ${publishResponse.backup.fileName}.`
          : "Published snapshot обновлен.",
      );
    } catch (error) {
      setMutationFeedback(error instanceof Error ? error.message : "Не удалось опубликовать draft snapshot.");
    } finally {
      setIsPublishingDraft(false);
    }
  };

  const handleDraftBackupCreate = async () => {
    try {
      setIsCreatingDraftBackup(true);
      setMutationFeedback(null);

      if (hasLocalDraftChangesRef.current) {
        await persistCurrentDraft();
      }

      const backupResponse = await createBackupArtifact({
        snapshotKind: "draft",
        backupKind: "manual_backup",
      });
      await loadDashboardData();
      setMutationFeedback(`Создан backup ${backupResponse.item.fileName}.`);
    } catch (error) {
      setMutationFeedback(error instanceof Error ? error.message : "Не удалось создать backup draft.");
    } finally {
      setIsCreatingDraftBackup(false);
    }
  };

  /** Создаёт серверный bundle вместе со всеми referenced assets и начинает скачивание. */
  const handleFullBackupExport = async () => {
    try {
      setIsCreatingDraftBackup(true);
      setMutationFeedback(null);
      if (hasLocalDraftChangesRef.current) {
        await persistCurrentDraft();
      }
      const backupResponse = await createBackupArtifact({
        snapshotKind: "draft",
        backupKind: "export_bundle",
      });
      const downloadLink = document.createElement("a");
      downloadLink.href = getBackupDownloadUrl(backupResponse.item.backupId);
      downloadLink.target = "_blank";
      downloadLink.rel = "noopener noreferrer";
      downloadLink.click();
      await loadDashboardData();
      setMutationFeedback(`Полный backup ${backupResponse.item.fileName} создан вместе с файлами.`);
    } catch (error) {
      setMutationFeedback(error instanceof Error ? error.message : "Не удалось выгрузить полный backup.");
    } finally {
      setIsCreatingDraftBackup(false);
    }
  };

  const handleBackupDelete = async (backupId: string) => {
    const isConfirmed = window.confirm("Удалить backup из registry и физически удалить его файл?");
    if (!isConfirmed) {
      return;
    }

    try {
      setBusyBackupId(backupId);
      setMutationFeedback(null);
      const deleteResponse = await deleteBackupArtifact(backupId);
      await loadDashboardData();
      setMutationFeedback(`Backup ${deleteResponse.item.fileName} удален.`);
    } catch (error) {
      setMutationFeedback(error instanceof Error ? error.message : "Не удалось удалить backup.");
    } finally {
      setBusyBackupId(null);
    }
  };

  const handleBackupDownload = (backupId: string) => {
    window.open(getBackupDownloadUrl(backupId), "_blank", "noopener,noreferrer");
  };

  /** Загружает следующую cursor-страницу истории, не дублируя уже показанные версии. */
  const handleLoadMoreSnapshotVersions = async () => {
    if (nextVersionBeforeSequence === null) {
      return;
    }

    try {
      const versionResponse = await fetchSnapshotVersions(nextVersionBeforeSequence);
      setSnapshotVersions((currentVersions) => {
        const knownRevisionIds = new Set(currentVersions.map((versionItem) => versionItem.revisionId));
        return [
          ...currentVersions,
          ...versionResponse.items.filter((versionItem) => !knownRevisionIds.has(versionItem.revisionId)),
        ];
      });
      setNextVersionBeforeSequence(versionResponse.nextBeforeSequence);
    } catch (error) {
      setMutationFeedback(error instanceof Error ? error.message : "Не удалось загрузить продолжение истории версий.");
    }
  };

  /** Восстанавливает историческую версию только после двух явных проверок администратора. */
  const handleSnapshotVersionRollback = async (versionItem: SnapshotVersionSummary) => {
    if (!draftChecksumSha256) {
      setMutationFeedback("Rollback доступен только после загрузки актуального draft из backend.");
      return;
    }
    if (
      hasLocalDraftChangesRef.current &&
      !window.confirm("В форме есть несохранённые изменения. Отменить их и продолжить rollback?")
    ) {
      return;
    }
    if (
      !window.confirm(
        `Восстановить версию #${versionItem.revisionSequence} (${versionItem.snapshotKind}, ${formatDateTime(versionItem.createdAt)}) как новый draft? Текущий draft будет сохранён в backup.`,
      )
    ) {
      return;
    }

    try {
      setBusyRevisionId(versionItem.revisionId);
      setMutationFeedback(null);
      const rollbackResponse = await rollbackSnapshotVersion(versionItem.revisionId, {
        expectedDraftChecksumSha256: draftChecksumSha256,
      });
      hasLocalDraftChangesRef.current = false;
      setDraftContent(rollbackResponse.snapshot.payload);
      setDraftChecksumSha256(rollbackResponse.snapshot.contentChecksumSha256);
      await loadDashboardData();
      setMutationFeedback(
        rollbackResponse.backup
          ? `Версия #${versionItem.revisionSequence} восстановлена как новый draft; предыдущий draft сохранён в ${rollbackResponse.backup.fileName}.`
          : `Версия #${versionItem.revisionSequence} восстановлена как новый draft.`,
      );
    } catch (error) {
      setMutationFeedback(error instanceof Error ? error.message : "Не удалось выполнить rollback версии.");
    } finally {
      setBusyRevisionId(null);
    }
  };

  const resolvePreferredBackupId = (excludedBackupId?: string): string | null => {
    const preferredBackupIds = [
      contentState.currentBackupArtifactId,
      ...backupArtifacts.map((backupItem) => backupItem.backupId),
    ].filter((backupId): backupId is string => Boolean(backupId));

    return preferredBackupIds.find((backupId) => backupId !== excludedBackupId) ?? null;
  };

  const toggleCandidateSection = (importCandidateId: string, sectionName: string) => {
    setCandidateSelections((currentSelections) => {
      const currentCandidateSelection = currentSelections[importCandidateId] ?? [];
      const nextCandidateSelection = currentCandidateSelection.includes(sectionName)
        ? currentCandidateSelection.filter((entry) => entry !== sectionName)
        : [...currentCandidateSelection, sectionName].sort();

      return {
        ...currentSelections,
        [importCandidateId]: nextCandidateSelection,
      };
    });
  };

  const handleImportCandidateFieldReview = async (importCandidateId: string) => {
    try {
      setBusyFieldReviewId(importCandidateId);
      setMutationFeedback(null);
      if (hasLocalDraftChangesRef.current) {
        await persistCurrentDraft();
        hasLocalDraftChangesRef.current = false;
      }
      const reviewResponse = await getImportCandidateFieldReview(importCandidateId);
      setCandidateFieldReviews((currentReviews) => ({
        ...currentReviews,
        [importCandidateId]: reviewResponse.fields,
      }));
      setCandidateFieldDrafts((currentDrafts) => ({
        ...currentDrafts,
        [importCandidateId]: createCandidateFieldDrafts(reviewResponse.fields, formatReviewValue),
      }));
      setMutationFeedback(`Полевой разбор готов: найдено изменений ${reviewResponse.fields.length}.`);
    } catch (error) {
      setMutationFeedback(error instanceof Error ? error.message : "Не удалось получить полевой разбор candidate.");
    } finally {
      setBusyFieldReviewId(null);
    }
  };

  /** Загружает полный report только по запросу, чтобы список candidates оставался лёгким. */
  const handleImportCandidateReport = async (importCandidateId: string) => {
    try {
      setBusyImportReportId(importCandidateId);
      setMutationFeedback(null);
      const reportResponse = await getImportCandidateReport(importCandidateId);
      setCandidateReports((currentReports) => ({
        ...currentReports,
        [importCandidateId]: reportResponse.report,
      }));
    } catch (error) {
      setMutationFeedback(error instanceof Error ? error.message : "Не удалось загрузить Import Report.");
    } finally {
      setBusyImportReportId(null);
    }
  };

  /** Выгружает уже загруженный report отдельным JSON-артефактом без повторного API-запроса. */
  const handleImportReportDownload = (importCandidateId: string) => {
    const importReport = candidateReports[importCandidateId];
    if (!importReport) {
      return;
    }
    const reportBlob = new Blob([JSON.stringify(importReport, null, 2)], {
      type: "application/json",
    });
    const objectUrl = URL.createObjectURL(reportBlob);
    const downloadLink = document.createElement("a");
    downloadLink.href = objectUrl;
    downloadLink.download = `${importCandidateId}.portfolio.import.report.json`;
    downloadLink.click();
    URL.revokeObjectURL(objectUrl);
  };

  const updateCandidateFieldDraft = (
    importCandidateId: string,
    path: string,
    patch: Partial<CandidateFieldDraft>,
  ) => {
    setCandidateFieldDrafts((currentDrafts) => ({
      ...currentDrafts,
      [importCandidateId]: {
        ...(currentDrafts[importCandidateId] ?? {}),
        [path]: {
          decision: currentDrafts[importCandidateId]?.[path]?.decision ?? "keep_current",
          editorValue: currentDrafts[importCandidateId]?.[path]?.editorValue ?? "",
          ...patch,
        },
      },
    }));
  };

  const setAllCandidateFieldsSelected = (importCandidateId: string, selected: boolean) => {
    setCandidateFieldDrafts((currentDrafts) => ({
      ...currentDrafts,
      [importCandidateId]: Object.fromEntries(
        Object.entries(currentDrafts[importCandidateId] ?? {}).map(([path, fieldDraft]) => [
          path,
          {
            ...fieldDraft,
            decision: selected
              ? "replace"
              : "keep_current",
          },
        ]),
      ),
    }));
  };

  const handleBackupCompare = async (backupId: string) => {
    const comparisonBackupId = resolvePreferredBackupId(backupId);
    const diffKey = `backup:${backupId}`;

    try {
      setBusyDiffKey(diffKey);
      setMutationFeedback(null);

      const diffResponse = comparisonBackupId
        ? await compareBackupToBackup(backupId, comparisonBackupId)
        : await compareBackupToSnapshot(backupId, "draft");

      setCurrentDiff(diffResponse.diff);
      setMutationFeedback(
        comparisonBackupId
          ? "Показан diff между выбранным backup и текущим опорным backup."
          : "Показан diff между выбранным backup и текущим draft snapshot.",
      );
    } catch (error) {
      setMutationFeedback(error instanceof Error ? error.message : "Не удалось построить diff для backup.");
    } finally {
      setBusyDiffKey(null);
    }
  };

  const handleImportCandidateCompareToDraft = async (importCandidateId: string) => {
    const diffKey = `candidate-draft:${importCandidateId}`;

    try {
      setBusyDiffKey(diffKey);
      setMutationFeedback(null);
      const diffResponse = await compareImportCandidateToSnapshot(importCandidateId, "draft");
      setCurrentDiff(diffResponse.diff);
      setMutationFeedback("Показан diff между import candidate и текущим draft snapshot.");
    } catch (error) {
      setMutationFeedback(
        error instanceof Error ? error.message : "Не удалось построить diff между кандидатом и draft.",
      );
    } finally {
      setBusyDiffKey(null);
    }
  };

  const handleImportCandidateCompareToBackup = async (importCandidateId: string) => {
    const comparisonBackupId = resolvePreferredBackupId();
    const diffKey = `candidate-backup:${importCandidateId}`;

    if (!comparisonBackupId) {
      setMutationFeedback("Сначала создайте хотя бы один backup, чтобы сравнить import candidate.");
      return;
    }

    try {
      setBusyDiffKey(diffKey);
      setMutationFeedback(null);
      const diffResponse = await compareImportCandidateToBackup(importCandidateId, comparisonBackupId);
      setCurrentDiff(diffResponse.diff);
      setMutationFeedback("Показан diff между import candidate и опорным backup.");
    } catch (error) {
      setMutationFeedback(
        error instanceof Error ? error.message : "Не удалось построить diff между кандидатом и backup.",
      );
    } finally {
      setBusyDiffKey(null);
    }
  };

  const handleImportCandidateApply = async (
    importCandidateId: string,
    replaceMode: ImportApplyMode,
  ) => {
    const selectedSections = candidateSelections[importCandidateId] ?? [];
    const fieldReview = candidateFieldReviews[importCandidateId] ?? [];
    const fieldDrafts = candidateFieldDrafts[importCandidateId] ?? {};
    const busyKey = `${importCandidateId}:${replaceMode}`;

    if (replaceMode === "partial_replace" && selectedSections.length === 0) {
      setMutationFeedback("Для выборочной замены нужно отметить хотя бы один раздел.");
      return;
    }

    if (replaceMode === "field_replace" && fieldReview.length === 0) {
      setMutationFeedback("Сначала откройте полевой разбор candidate.");
      return;
    }

    let selectedFieldPatches: Array<{ path: string; operation: "set" | "remove" | "merge"; value?: unknown }> = [];
    if (replaceMode === "field_replace") {
      selectedFieldPatches = fieldReview
        .filter((reviewField) => ["replace", "merge"].includes(fieldDrafts[reviewField.path]?.decision ?? ""))
        .map((reviewField) => {
          const fieldDecision = fieldDrafts[reviewField.path]?.decision;
          const patchOperation = fieldDecision === "merge" ? "merge" : reviewField.operation;
          return {
            path: reviewField.path,
            operation: patchOperation,
            ...(patchOperation === "set" || patchOperation === "merge"
              ? { value: reviewField.candidateValue }
              : {}),
          };
        });
    }

    const selectedSensitiveFieldPaths = findSensitiveImportFieldPaths(
      selectedFieldPatches.map((fieldPatch) => fieldPatch.path),
    );
    const replacesWholeProfile =
      replaceMode === "full_replace" ||
      (replaceMode === "partial_replace" && selectedSections.includes("profile"));

    if (
      (selectedSensitiveFieldPaths.length > 0 || replacesWholeProfile) &&
      !window.confirm(
        replacesWholeProfile
          ? "Замена profile может изменить email, телефон, мессенджеры, адрес или профильные ссылки. Подтвердить изменение чувствительных полей?"
          : `Вы выбрали замену контактных данных (${selectedSensitiveFieldPaths.join(", ")}). Подтвердить изменение чувствительных полей?`,
      )
    ) {
      return;
    }

    const isConfirmed = window.confirm(
      replaceMode === "full_replace"
        ? "Полностью заменить текущий draft содержимым import candidate? Перед заменой будет создан backup."
        : replaceMode === "field_replace"
          ? selectedFieldPatches.length > 0
            ? `Применить выбранные изменения полей (${selectedFieldPatches.length})? Перед заменой будет создан backup.`
            : "Сохранить решения keep current / skip без изменения draft? Backup и новая версия не создаются."
          : `Применить к draft только выбранные разделы (${selectedSections.join(", ")})? Перед заменой будет создан backup.`,
    );

    if (!isConfirmed) {
      return;
    }

    try {
      setBusyImportActionKey(busyKey);
      setMutationFeedback(null);

      if (hasLocalDraftChangesRef.current) {
        await persistCurrentDraft();
      }

      const applyResponse = await applyImportCandidateToDraft(importCandidateId, {
        replaceMode,
        sections: replaceMode === "partial_replace" ? selectedSections : [],
        fields: replaceMode === "field_replace" ? selectedFieldPatches : [],
        fieldDecisions:
          replaceMode === "field_replace"
            ? fieldReview.map((reviewField) => ({
                path: reviewField.path,
                decision: fieldDrafts[reviewField.path]?.decision ?? "keep_current",
              }))
            : [],
      });

      hasLocalDraftChangesRef.current = false;
      setDraftContent(applyResponse.snapshot.payload);
      await loadDashboardData();
      setCandidateFieldReviews((currentReviews) => {
        const nextReviews = { ...currentReviews };
        delete nextReviews[importCandidateId];
        return nextReviews;
      });
      setCandidateFieldDrafts((currentDrafts) => {
        const nextDrafts = { ...currentDrafts };
        delete nextDrafts[importCandidateId];
        return nextDrafts;
      });
      setCandidateReports((currentReports) => {
        const nextReports = { ...currentReports };
        delete nextReports[importCandidateId];
        return nextReports;
      });
      setMutationFeedback(
        applyResponse.replaceMode === "field_replace" && applyResponse.appliedFields.length === 0
          ? `Решения Import Report сохранены без изменения draft (report ${applyResponse.reportId}, request ${applyResponse.requestId ?? "n/a"}).`
          : applyResponse.backup
            ? `Import candidate применен (${applyResponse.replaceMode}); предыдущий draft сохранен в backup ${applyResponse.backup.fileName}.`
            : `Import candidate применен (${applyResponse.replaceMode}).`,
      );
    } catch (error) {
      setMutationFeedback(error instanceof Error ? error.message : "Не удалось применить import candidate.");
    } finally {
      setBusyImportActionKey(null);
    }
  };

  if (!isAuthResolved) {
    return (
      <div className="admin-auth-shell">
        <section className="admin-auth-card">
          <p className="admin-auth-card__eyebrow">Admin access</p>
          <h1 className="admin-auth-card__title">Проверяю административную сессию</h1>
          <p className="admin-auth-card__description">
            Панель ждёт подтверждения входа, прежде чем открывать контент, импорт и аудит.
          </p>
        </section>
      </div>
    );
  }

  if (!adminSession) {
    return (
      <div className="admin-auth-shell">
        <section className="admin-auth-card">
          <p className="admin-auth-card__eyebrow">Admin access</p>
          <h1 className="admin-auth-card__title">Вход в административную панель</h1>
          <p className="admin-auth-card__description">
            Доступ к публикации, импортам, бэкапам и аналитике открыт только после входа по данным из `.env`.
          </p>
          <form className="admin-auth-form" onSubmit={(event) => void handleAdminLogin(event)}>
            <label className="admin-field">
              <span>Логин</span>
              <input
                type="text"
                autoComplete="username"
                value={loginRequest.login}
                onChange={(event) =>
                  setLoginRequest((currentRequest) => ({
                    ...currentRequest,
                    login: event.target.value,
                  }))
                }
              />
            </label>
            <label className="admin-field">
              <span>Пароль</span>
              <input
                type="password"
                autoComplete="current-password"
                value={loginRequest.password}
                onChange={(event) =>
                  setLoginRequest((currentRequest) => ({
                    ...currentRequest,
                    password: event.target.value,
                  }))
                }
              />
            </label>
            {authError ? <div className="admin-runtime-alert">{authError}</div> : null}
            <button
              type="submit"
              className="admin-button admin-button--primary"
              disabled={isAuthenticating || !loginRequest.login || !loginRequest.password}
            >
              {isAuthenticating ? "Выполняю вход..." : "Войти в админку"}
            </button>
          </form>
        </section>
      </div>
    );
  }

  const contentStateWarnings = pickStringArray(contentState.sourceMetadata.warnings);
  const contentStateOverrides = pickStringArray(contentState.sourceMetadata.manualOverrides);

  return (
    <div className="admin-shell">
      <header className="admin-hero">
        <div>
          <p className="admin-hero__eyebrow">Admin control room</p>
          <h1 className="admin-hero__title">Панель управления контентом и аналитикой</h1>
          <p className="admin-hero__description">
            Здесь редактируется весь snapshot резюме: профиль, опыт, проекты, компетенции,
            дипломы, сертификаты, SEO, локализация и настройки доступности. Полный backup
            переносит данные и прикреплённые файлы на другой сервер.
          </p>
        </div>
        <div className="admin-hero__actions">
          <div className="admin-session-pill">
            <span>{adminSession.login}</span>
            <strong>до {formatDateTime(adminSession.expiresAt)}</strong>
          </div>
          <button
            type="button"
            className="admin-button admin-button--primary"
            onClick={() => void handleDraftSave()}
            disabled={isSavingDraft || isPublishingDraft}
          >
            {isSavingDraft ? "Сохраняю draft..." : "Сохранить draft"}
          </button>
          <button
            type="button"
            className="admin-button admin-button--secondary"
            onClick={() => void handleDraftPublish()}
            disabled={isSavingDraft || isPublishingDraft}
          >
            {isPublishingDraft ? "Публикую..." : "Опубликовать draft"}
          </button>
          <button
            type="button"
            className="admin-button admin-button--secondary"
            onClick={() => void handleFullBackupExport()}
            disabled={isCreatingDraftBackup}
          >
            {isCreatingDraftBackup ? "Собираю backup..." : "Полный backup с файлами"}
          </button>
          <button type="button" className="admin-button admin-button--ghost" onClick={handleDraftExport}>
            JSON без файлов
          </button>
          <label className="admin-button admin-button--secondary">
            Загрузить draft
            <input type="file" accept="application/json" hidden onChange={handleDraftImport} />
          </label>
          <a className="admin-button admin-button--secondary" href="/grafana/" target="_blank" rel="noreferrer">
            Открыть Grafana
          </a>
          <button type="button" className="admin-button admin-button--ghost" onClick={() => void handleAdminLogout()}>
            Выйти
          </button>
        </div>
      </header>

      <div className="admin-runtime-note">
        <span className={`admin-runtime-note__badge admin-runtime-note__badge--${dashboardSource}`}>
          {dashboardSource === "live_api" ? "Live API" : "Preview fallback"}
        </span>
        <span className="admin-runtime-note__text">
          {dashboardSource === "live_api"
            ? "Админка читает snapshot, analytics, system state и logs из backend API."
            : "Админка временно показывает встроенные preview-данные до подключения backend API."}
        </span>
      </div>

      {dashboardLoadError ? (
        <div className="admin-runtime-alert">
          <strong>Admin API fallback:</strong> {dashboardLoadError}
        </div>
      ) : null}

      {mutationFeedback ? <div className="admin-runtime-alert">{mutationFeedback}</div> : null}

      {!analyticsIsReliable ? (
        <div className="admin-runtime-alert">
          <strong>Аналитика недоступна:</strong> PostgreSQL не подтвердил данные. Демонстрационные числа отключены,
          поэтому метрики показаны как «—», а не как вымышленные посещения.
        </div>
      ) : null}

      <section className="admin-summary-grid">
        <article className="admin-stat-card">
          <span className="admin-stat-card__label">Посетители / уникальные сессии</span>
          <strong className="admin-stat-card__value">
            {analyticsIsReliable ? analyticsSnapshot.allTimeTotals.sessions.toLocaleString("ru-RU") : "—"}
          </strong>
          <span className="admin-stat-card__hint">Повтор одной сессии не учитывается 12 часов</span>
        </article>
        <article className="admin-stat-card">
          <span className="admin-stat-card__label">All-time section views</span>
          <strong className="admin-stat-card__value">
            {analyticsIsReliable ? analyticsSnapshot.allTimeTotals.sectionViews.toLocaleString("ru-RU") : "—"}
          </strong>
          <span className="admin-stat-card__hint">Daily retention: 365 дней</span>
        </article>
        <article className="admin-stat-card">
          <span className="admin-stat-card__label">All-time section clicks</span>
          <strong className="admin-stat-card__value">
            {analyticsIsReliable ? analyticsSnapshot.allTimeTotals.sectionClicks.toLocaleString("ru-RU") : "—"}
          </strong>
          <span className="admin-stat-card__hint">Daily retention: 365 дней</span>
        </article>
        <article className="admin-stat-card">
          <span className="admin-stat-card__label">Grafana</span>
          <strong className="admin-stat-card__value">
            {runtimeHealth.grafanaEnabled ? "Enabled" : "Fallback mode"}
          </strong>
          <a className="admin-stat-card__hint" href="/grafana/" target="_blank" rel="noreferrer">
            Открыть защищённые дашборды
          </a>
        </article>
      </section>

      <section className="admin-grid">
        <PortfolioContentEditor
          content={draftContent}
          assets={contentAssets}
          assetsLoadError={contentAssetsLoadError}
          onChange={handleDraftContentChange}
          onUploadAsset={handleContentAssetUpload}
          onDeleteAsset={handleContentAssetDelete}
        />

        <article className="admin-card">
          <h2 className="admin-card__title">Preview и consent</h2>
          <label className="admin-field">
            <span>Язык предпросмотра</span>
            <select
              value={previewLocale}
              onChange={(event) => setPreviewLocale(event.target.value as "ru" | "en")}
            >
              <option value="ru">Русский</option>
              <option value="en">English</option>
            </select>
          </label>
          <div className="admin-preview">
            <p className="admin-preview__name">{deferredDraftContent.profile.displayName[previewLocale]}</p>
            <p className="admin-preview__headline">{deferredDraftContent.profile.headline[previewLocale]}</p>
            <p className="admin-preview__summary">{deferredDraftContent.profile.summary[previewLocale]}</p>
          </div>
          <div className="admin-inline-note">
            <strong>{consentContent.modalTitle[previewLocale]}</strong>
            <p>{consentContent.modalBodyMarkdown[previewLocale]}</p>
          </div>
        </article>

        <article className="admin-card admin-card--wide">
          <div className="admin-card__header">
            <div>
              <h2 className="admin-card__title">История версий и rollback</h2>
              <p className="admin-card__description">
                Каждое сохранение, публикация, импорт и восстановление создают неизменяемую версию.
                Rollback никогда не меняет published напрямую: выбранное состояние становится новым draft.
              </p>
            </div>
          </div>
          {snapshotVersions.length > 0 ? (
            <div className="admin-table-like">
              {snapshotVersions.map((versionItem) => (
                <div key={versionItem.revisionId} className="admin-table-like__row">
                  <div>
                    <strong>Версия #{versionItem.revisionSequence}</strong>
                    <p>{versionItem.snapshotKind} • {versionItem.sourceAction}</p>
                  </div>
                  <div>
                    <strong>{formatDateTime(versionItem.createdAt)}</strong>
                    <p>{versionItem.createdByActor} • {versionItem.contentChecksumSha256.slice(0, 12)}</p>
                  </div>
                  <div className="admin-row-actions">
                    <button
                      type="button"
                      className="admin-button admin-button--ghost-danger"
                      onClick={() => void handleSnapshotVersionRollback(versionItem)}
                      disabled={busyRevisionId !== null || dashboardSource !== "live_api"}
                    >
                      {busyRevisionId === versionItem.revisionId ? "Восстанавливаю..." : "Восстановить в draft"}
                    </button>
                  </div>
                </div>
              ))}
              {nextVersionBeforeSequence !== null ? (
                <button
                  type="button"
                  className="admin-button admin-button--secondary"
                  onClick={() => void handleLoadMoreSnapshotVersions()}
                  disabled={busyRevisionId !== null}
                >
                  Показать более ранние версии
                </button>
              ) : null}
            </div>
          ) : (
            <p className="admin-card__description">
              История появится после применения миграции и первого сохранения draft.
            </p>
          )}
        </article>

        <article className="admin-card admin-card--wide">
          <div className="admin-card__header">
            <div>
              <h2 className="admin-card__title">Аналитика по дням</h2>
              <p className="admin-card__description">
                Графики собираются только из обезличенных агрегатов по сессиям, просмотрам и кликам.
              </p>
            </div>
          </div>
          <div className="admin-chart-grid">
            <div className="admin-chart-card">
              <h3>Sessions</h3>
              <div className="admin-bar-list">
                {analyticsSnapshot.sessionsLast7Days.map((point) => (
                  <div key={`sessions-${point.label}`} className="admin-bar-row">
                    <span className="admin-bar-row__label">{point.label}</span>
                    <div className="admin-bar-row__track">
                      <div
                        className="admin-bar-row__fill"
                        style={{ width: `${(point.value / sessionSeriesMax) * 100}%` }}
                      />
                    </div>
                    <span className="admin-bar-row__value">
                      {point.value}
                      {point.blockedValue ? ` / blocked ${point.blockedValue}` : ""}
                    </span>
                  </div>
                ))}
              </div>
            </div>
            <div className="admin-chart-card">
              <h3>Section views</h3>
              <div className="admin-bar-list">
                {analyticsSnapshot.viewsLast7Days.map((point) => (
                  <div key={`views-${point.label}`} className="admin-bar-row">
                    <span className="admin-bar-row__label">{point.label}</span>
                    <div className="admin-bar-row__track">
                      <div
                        className="admin-bar-row__fill admin-bar-row__fill--views"
                        style={{ width: `${(point.value / viewSeriesMax) * 100}%` }}
                      />
                    </div>
                    <span className="admin-bar-row__value">
                      {point.value}
                      {point.blockedValue ? ` / blocked ${point.blockedValue}` : ""}
                    </span>
                  </div>
                ))}
              </div>
            </div>
            <div className="admin-chart-card">
              <h3>Section clicks</h3>
              <div className="admin-bar-list">
                {analyticsSnapshot.clicksLast7Days.map((point) => (
                  <div key={`clicks-${point.label}`} className="admin-bar-row">
                    <span className="admin-bar-row__label">{point.label}</span>
                    <div className="admin-bar-row__track">
                      <div
                        className="admin-bar-row__fill admin-bar-row__fill--clicks"
                        style={{ width: `${(point.value / clickSeriesMax) * 100}%` }}
                      />
                    </div>
                    <span className="admin-bar-row__value">
                      {point.value}
                      {point.blockedValue ? ` / blocked ${point.blockedValue}` : ""}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </article>

        <article className="admin-card">
          <h2 className="admin-card__title">Top sections и CTA</h2>
          <div className="admin-ranked-list">
            {analyticsSnapshot.topSections.map((sectionItem) => (
              <div key={sectionItem.key} className="admin-ranked-row">
                <span>{sectionItem.label.ru}</span>
                <strong>{sectionItem.total}</strong>
              </div>
            ))}
          </div>
          <div className="admin-divider" />
          <div className="admin-ranked-list">
            {analyticsSnapshot.topActions.map((actionItem) => (
              <div key={actionItem.key} className="admin-ranked-row">
                <span>{actionItem.label.ru}</span>
                <strong>{actionItem.total}</strong>
              </div>
            ))}
          </div>
        </article>

        <article className="admin-card">
          <h2 className="admin-card__title">Content state</h2>
          <div className="admin-meta-list">
            <div className="admin-meta-row">
              <span>State key</span>
              <strong>{contentState.stateKey}</strong>
            </div>
            <div className="admin-meta-row">
              <span>Last import status</span>
              <strong>{contentState.lastImportStatus}</strong>
            </div>
            <div className="admin-meta-row">
              <span>Last imported at</span>
              <strong>{contentState.lastImportedAt ? formatDateTime(contentState.lastImportedAt) : "never"}</strong>
            </div>
            <div className="admin-meta-row">
              <span>Pending candidate</span>
              <strong>{contentState.pendingImportCandidateId ?? "none"}</strong>
            </div>
            <div className="admin-meta-row">
              <span>Current backup</span>
              <strong>{contentState.currentBackupArtifactId ?? "none"}</strong>
            </div>
          </div>
          <div className="admin-chip-list">
            {contentStateWarnings.map((warning) => (
              <span key={warning} className="admin-chip admin-chip--warning">
                {warning}
              </span>
            ))}
            {contentStateOverrides.map((overridePath) => (
              <span key={overridePath} className="admin-chip">
                override: {overridePath}
              </span>
            ))}
          </div>
        </article>

        <article className="admin-card admin-card--wide">
          <div className="admin-card__header">
            <div>
              <h2 className="admin-card__title">Backup registry</h2>
              <p className="admin-card__description">
                Переносимые bundle-файлы дополняют историю в БД и защищают операции replace/rollback.
              </p>
            </div>
            <button
              type="button"
              className="admin-button admin-button--secondary"
              onClick={() => void handleDraftBackupCreate()}
              disabled={isCreatingDraftBackup || isSavingDraft || isPublishingDraft}
            >
              {isCreatingDraftBackup ? "Создаю backup..." : "Создать backup draft"}
            </button>
          </div>
          <div className="admin-table-like">
            {backupArtifacts.map((backupItem) => (
              <div key={backupItem.backupId} className="admin-table-like__row">
                <div>
                  <strong>{backupItem.fileName}</strong>
                  <p>{backupItem.backupKind} • {backupItem.snapshotKind}</p>
                </div>
                <div>
                  <strong>{formatBytes(backupItem.fileSizeBytes)}</strong>
                  <p>{formatDateTime(backupItem.createdAt)}</p>
                </div>
                <div className="admin-row-actions">
                  <button
                    type="button"
                    className="admin-button admin-button--ghost"
                    onClick={() => handleBackupDownload(backupItem.backupId)}
                    disabled={busyBackupId === backupItem.backupId}
                  >
                    Скачать
                  </button>
                  <button
                    type="button"
                    className="admin-button admin-button--ghost"
                    onClick={() => void handleBackupCompare(backupItem.backupId)}
                    disabled={busyDiffKey === `backup:${backupItem.backupId}`}
                  >
                    {busyDiffKey === `backup:${backupItem.backupId}` ? "Сравниваю..." : "Сравнить"}
                  </button>
                  <button
                    type="button"
                    className="admin-button admin-button--ghost-danger"
                    onClick={() => void handleBackupDelete(backupItem.backupId)}
                    disabled={busyBackupId === backupItem.backupId}
                  >
                    {busyBackupId === backupItem.backupId ? "Удаляю..." : "Удалить"}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </article>

        <article className="admin-card admin-card--wide">
          <div className="admin-card__header">
            <div>
              <h2 className="admin-card__title">Import control version</h2>
              <p className="admin-card__description">
                Импорт работает как staged review: можно сравнить с draft или backup, затем применить
                полностью, выборочно по разделам или по отдельным полям. По умолчанию ничего не заменяется.
              </p>
            </div>
            <label className="admin-button admin-button--secondary">
              {isUploadingImportCandidate ? "Загружаю candidate..." : "Загрузить candidate"}
              <input
                type="file"
                accept="application/json,.json,application/pdf,.pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,.docx,application/vnd.oasis.opendocument.text,.odt,text/markdown,.md,text/plain,.txt,text/html,.html,.htm"
                hidden
                disabled={isUploadingImportCandidate || Boolean(busyImportActionKey)}
                onChange={handleImportCandidateUpload}
              />
            </label>
          </div>

          {currentDiff ? (
            <div className="admin-diff-card">
              <div className="admin-meta-list">
                <div className="admin-meta-row">
                  <span>Left</span>
                  <strong>{currentDiff.leftLabel}</strong>
                </div>
                <div className="admin-meta-row">
                  <span>Right</span>
                  <strong>{currentDiff.rightLabel}</strong>
                </div>
                <div className="admin-meta-row">
                  <span>Changed paths</span>
                  <strong>{currentDiff.summary.changedPathsCount}</strong>
                </div>
                <div className="admin-meta-row">
                  <span>Changed sections</span>
                  <strong>{currentDiff.summary.sectionsChangedCount}</strong>
                </div>
              </div>
              <div className="admin-chip-list">
                {currentDiff.sections.map((sectionName) => (
                  <span key={sectionName} className="admin-chip admin-chip--warning">
                    {sectionName}
                  </span>
                ))}
              </div>
              <div className="admin-diff-path-list">
                {currentDiff.changedPaths.slice(0, 12).map((changedPath) => (
                  <code key={changedPath} className="admin-diff-path">
                    {changedPath}
                  </code>
                ))}
              </div>
              {currentDiff.changedPaths.length > 12 ? (
                <p className="admin-card__description">
                  Показаны первые 12 путей из {currentDiff.changedPaths.length}.
                </p>
              ) : null}
            </div>
          ) : null}

          {importCandidates.length === 0 ? (
            <p className="admin-card__description">
              Пока нет staged import-кандидатов. Загрузите export/import bundle, чтобы открыть review workflow.
            </p>
          ) : null}

          {importCandidates.map((candidateItem) => {
            const selectedSections = candidateSelections[candidateItem.importCandidateId] ?? [];
            const importReport = candidateReports[candidateItem.importCandidateId];
            const reportIssueGroups: Array<{
              title: string;
              items: ImportReport["warnings"];
              openByDefault?: boolean;
            }> = importReport
              ? [
                  { title: "Ошибки валидации", items: importReport.validationErrors, openByDefault: true },
                  { title: "Конфликты", items: importReport.conflicts },
                  { title: "Пропущенные поля", items: importReport.missingFields },
                  { title: "Предупреждения", items: importReport.warnings },
                ]
              : [];
            const fieldReview = candidateFieldReviews[candidateItem.importCandidateId] ?? [];
            const fieldDrafts = candidateFieldDrafts[candidateItem.importCandidateId] ?? {};
            const isResumeCandidate = candidateItem.reviewSummary.sourceType?.startsWith("resume_") === true;
            const fieldReviewSections = [...new Set(fieldReview.map((reviewField) => reviewField.section))];
            const selectedFieldCount = fieldReview.filter(
              (reviewField) => ["replace", "merge"].includes(fieldDrafts[reviewField.path]?.decision ?? ""),
            ).length;
            const draftCompareKey = `candidate-draft:${candidateItem.importCandidateId}`;
            const backupCompareKey = `candidate-backup:${candidateItem.importCandidateId}`;
            const partialApplyKey = `${candidateItem.importCandidateId}:partial_replace`;
            const fieldApplyKey = `${candidateItem.importCandidateId}:field_replace`;
            const fullApplyKey = `${candidateItem.importCandidateId}:full_replace`;

            return (
              <div key={candidateItem.importCandidateId} className="admin-import-card">
                <div className="admin-meta-list">
                  <div className="admin-meta-row">
                    <span>Candidate</span>
                    <strong>{candidateItem.importCandidateId}</strong>
                  </div>
                  <div className="admin-meta-row">
                    <span>Status</span>
                    <strong>{candidateItem.parseStatus}</strong>
                  </div>
                  <div className="admin-meta-row">
                    <span>Created</span>
                    <strong>{formatDateTime(candidateItem.createdAt)}</strong>
                  </div>
                  <div className="admin-meta-row">
                    <span>Warnings</span>
                    <strong>{candidateItem.reviewSummary.warningsCount}</strong>
                  </div>
                  <div className="admin-meta-row">
                    <span>Source</span>
                    <strong>{candidateItem.reviewSummary.sourceFileName ?? candidateItem.reviewSummary.sourceType ?? "unknown"}</strong>
                  </div>
                  <div className="admin-meta-row">
                    <span>Layout</span>
                    <strong>{candidateItem.reviewSummary.detectedLayout ?? "structured JSON"}</strong>
                  </div>
                  <div className="admin-meta-row">
                    <span>Can replace fully</span>
                    <strong>{candidateItem.reviewSummary.canReplaceFully ? "yes" : "no"}</strong>
                  </div>
                </div>
                {isResumeCandidate ? (
                  <p className="admin-card__description">
                    Для CV доступно только безопасное применение по полям. Оно не заменяет avatar,
                    контакты и другие значения, которых не было в исходном резюме.
                  </p>
                ) : (
                  <>
                    <div className="admin-chip-list">
                      {candidateItem.reviewSummary.replaceableSections.map((sectionName) => {
                        const isSelected = selectedSections.includes(sectionName);

                        return (
                          <button
                            key={sectionName}
                            type="button"
                            className={`admin-chip admin-chip--toggle${isSelected ? " admin-chip--selected" : ""}`}
                            onClick={() => toggleCandidateSection(candidateItem.importCandidateId, sectionName)}
                          >
                            {sectionName}
                          </button>
                        );
                      })}
                    </div>
                    <p className="admin-card__description">
                      Для partial replace выбрано: {selectedSections.length > 0 ? selectedSections.join(", ") : "ничего"}.
                    </p>
                  </>
                )}
                <div className="admin-field-review-toolbar">
                  <button
                    type="button"
                    className="admin-button admin-button--secondary"
                    onClick={() => void handleImportCandidateReport(candidateItem.importCandidateId)}
                    disabled={busyImportReportId === candidateItem.importCandidateId}
                  >
                    {busyImportReportId === candidateItem.importCandidateId
                      ? "Загружаю report..."
                      : importReport
                        ? "Обновить Import Report"
                        : "Открыть Import Report"}
                  </button>
                  {importReport ? (
                    <button
                      type="button"
                      className="admin-button admin-button--ghost"
                      onClick={() => handleImportReportDownload(candidateItem.importCandidateId)}
                    >
                      Скачать report JSON
                    </button>
                  ) : null}
                  <button
                    type="button"
                    className="admin-button admin-button--secondary"
                    onClick={() => void handleImportCandidateFieldReview(candidateItem.importCandidateId)}
                    disabled={busyFieldReviewId === candidateItem.importCandidateId || Boolean(busyImportActionKey)}
                  >
                    {busyFieldReviewId === candidateItem.importCandidateId
                      ? "Разбираю поля..."
                      : fieldReview.length > 0
                        ? "Обновить разбор по полям"
                        : "Разобрать по полям"}
                  </button>
                  {fieldReview.length > 0 ? (
                    <>
                      {!isResumeCandidate ? (
                        <button
                          type="button"
                          className="admin-button admin-button--ghost"
                          onClick={() => setAllCandidateFieldsSelected(candidateItem.importCandidateId, true)}
                        >
                          Заменить всё
                        </button>
                      ) : null}
                      <button
                        type="button"
                        className="admin-button admin-button--ghost"
                        onClick={() => setAllCandidateFieldsSelected(candidateItem.importCandidateId, false)}
                      >
                        Оставить всё
                      </button>
                      <span className="admin-field-review-toolbar__count">
                        {selectedFieldCount} / {fieldReview.length}
                      </span>
                    </>
                  ) : null}
                </div>
                {importReport ? (
                  <section className="admin-import-report" aria-label="Import Report">
                    <div className="admin-meta-list">
                      <div className="admin-meta-row">
                        <span>Report</span>
                        <strong>{importReport.reportVersion}</strong>
                      </div>
                      <div className="admin-meta-row">
                        <span>Confidence</span>
                        <strong>{Math.round(importReport.confidence.overall * 100)}%</strong>
                      </div>
                      <div className="admin-meta-row">
                        <span>Missing / conflicts</span>
                        <strong>{importReport.missingFields.length} / {importReport.conflicts.length}</strong>
                      </div>
                      <div className="admin-meta-row">
                        <span>Validation errors</span>
                        <strong>{importReport.validationErrors.length}</strong>
                      </div>
                      <div className="admin-meta-row">
                        <span>Base version</span>
                        <strong>{importReport.baseVersion?.slice(0, 16) ?? "not set"}</strong>
                      </div>
                    </div>
                    <div className="admin-chip-list">
                      {importReport.detectedSections.map((sectionName) => (
                        <span key={sectionName} className="admin-chip">{sectionName}</span>
                      ))}
                    </div>
                    {reportIssueGroups.map((issueGroup) => (
                      <details
                        key={issueGroup.title}
                        className="admin-import-report__details"
                        open={issueGroup.openByDefault && issueGroup.items.length > 0}
                      >
                        <summary>{issueGroup.title} ({issueGroup.items.length})</summary>
                        <div className="admin-import-report__list">
                          {issueGroup.items.map((issueItem, issueIndex) => (
                            <div key={`${issueItem.code}:${issueItem.path ?? issueIndex}`}>
                              <strong>{issueItem.code}</strong>
                              <span>{issueItem.path ?? "document"}</span>
                              <p>{issueItem.message}</p>
                            </div>
                          ))}
                        </div>
                      </details>
                    ))}
                    <details className="admin-import-report__details">
                      <summary>Provenance ({importReport.provenance.length})</summary>
                      <div className="admin-import-report__list">
                        {importReport.provenance.slice(0, IMPORT_REPORT_VISIBLE_ITEM_LIMIT).map((provenanceItem) => (
                          <div key={`${provenanceItem.path}:${provenanceItem.sourceReference}`}>
                            <strong>{provenanceItem.path}</strong>
                            <span>{provenanceItem.sourceKind} • {provenanceItem.sourceSection}</span>
                          </div>
                        ))}
                      </div>
                    </details>
                    <details className="admin-import-report__details">
                      <summary>Решения по полям ({importReport.comparisons.length})</summary>
                      <div className="admin-import-report__list">
                        {importReport.comparisons.slice(0, IMPORT_REPORT_VISIBLE_ITEM_LIMIT).map((comparisonItem) => (
                          <div key={comparisonItem.path}>
                            <strong>{comparisonItem.path}</strong>
                            <span>
                              {comparisonItem.decision} • {comparisonItem.status} • {Math.round(comparisonItem.confidence * 100)}%
                            </span>
                          </div>
                        ))}
                      </div>
                    </details>
                  </section>
                ) : null}
                {fieldReview.length > 0 ? (
                  <div className="admin-field-review">
                    {fieldReviewSections.map((sectionName) => (
                      <details key={sectionName} className="admin-field-review__section" open>
                        <summary>
                          <span>{sectionName}</span>
                          <strong>{fieldReview.filter((reviewField) => reviewField.section === sectionName).length}</strong>
                        </summary>
                        <div className="admin-field-review__list">
                          {fieldReview
                            .filter((reviewField) => reviewField.section === sectionName)
                            .map((reviewField) => {
                              const fieldDraft = fieldDrafts[reviewField.path] ?? {
                                decision: "keep_current",
                                editorValue: formatReviewValue(reviewField.candidateValue),
                              };

                              return (
                                <article
                                  key={reviewField.path}
                                  className={`admin-field-change admin-field-change--${reviewField.changeKind}`}
                                >
                                  <div className="admin-field-change__choice">
                                    <select
                                      value={fieldDraft.decision}
                                      onChange={(event) => updateCandidateFieldDraft(
                                        candidateItem.importCandidateId,
                                        reviewField.path,
                                        { decision: event.target.value as CandidateFieldDraft["decision"] },
                                      )}
                                      aria-label={`Решение для ${reviewField.label}`}
                                    >
                                      <option value="keep_current">
                                        {reviewField.hasCurrentValue ? "Оставить текущее" : "Сохранить отсутствие"}
                                      </option>
                                      <option value="skip">Пропустить как неподтверждённое</option>
                                      <option value="replace">
                                        {reviewField.operation === "remove" ? "Удалить" : "Заменить"}
                                      </option>
                                      {reviewField.canMerge ? <option value="merge">Объединить списки</option> : null}
                                    </select>
                                    <span>
                                      <strong>{reviewField.label}</strong>
                                      <code>{reviewField.path}</code>
                                    </span>
                                    <em>{reviewField.changeKind}</em>
                                  </div>
                                  <div className="admin-field-change__comparison">
                                    <div>
                                      <span>Сейчас</span>
                                      <pre>{reviewField.hasCurrentValue ? formatReviewValue(reviewField.currentValue) : "Нет поля"}</pre>
                                    </div>
                                    <div>
                                      <span>После импорта</span>
                                      {reviewField.operation === "remove" ? (
                                        <p className="admin-field-change__remove">Поле будет удалено</p>
                                      ) : <pre>{formatReviewValue(reviewField.candidateValue)}</pre>}
                                    </div>
                                  </div>
                                </article>
                              );
                            })}
                        </div>
                      </details>
                    ))}
                  </div>
                ) : null}
                <div className="admin-row-actions">
                  <button
                    type="button"
                    className="admin-button admin-button--secondary"
                    onClick={() => void handleImportCandidateCompareToDraft(candidateItem.importCandidateId)}
                    disabled={busyDiffKey === draftCompareKey}
                  >
                    {busyDiffKey === draftCompareKey ? "Сравниваю..." : "Сравнить с draft"}
                  </button>
                  <button
                    type="button"
                    className="admin-button admin-button--secondary"
                    onClick={() => void handleImportCandidateCompareToBackup(candidateItem.importCandidateId)}
                    disabled={busyDiffKey === backupCompareKey}
                  >
                    {busyDiffKey === backupCompareKey ? "Сравниваю..." : "Сравнить с backup"}
                  </button>
                  <button
                    type="button"
                    className="admin-button admin-button--primary"
                    onClick={() => void handleImportCandidateApply(candidateItem.importCandidateId, "field_replace")}
                    disabled={
                      fieldReview.length === 0 ||
                      busyImportActionKey === fullApplyKey ||
                      busyImportActionKey === partialApplyKey ||
                      busyImportActionKey === fieldApplyKey
                    }
                  >
                    {busyImportActionKey === fieldApplyKey
                      ? "Сохраняю решения..."
                      : selectedFieldCount > 0
                        ? "Применить отмеченные поля"
                        : "Сохранить решения без замены"}
                  </button>
                  {!isResumeCandidate ? (
                    <>
                      <button
                        type="button"
                        className="admin-button admin-button--primary"
                        onClick={() => void handleImportCandidateApply(candidateItem.importCandidateId, "partial_replace")}
                        disabled={
                          busyImportActionKey === fullApplyKey ||
                          busyImportActionKey === partialApplyKey ||
                          busyImportActionKey === fieldApplyKey
                        }
                      >
                        {busyImportActionKey === partialApplyKey ? "Применяю..." : "Подтверждаю выборочную замену"}
                      </button>
                      <button
                        type="button"
                        className="admin-button admin-button--ghost"
                        onClick={() => void handleImportCandidateApply(candidateItem.importCandidateId, "full_replace")}
                        disabled={
                          !candidateItem.reviewSummary.canReplaceFully ||
                          busyImportActionKey === fullApplyKey ||
                          busyImportActionKey === partialApplyKey ||
                          busyImportActionKey === fieldApplyKey
                        }
                      >
                        {busyImportActionKey === fullApplyKey ? "Заменяю..." : "Полностью заменить"}
                      </button>
                    </>
                  ) : null}
                </div>
              </div>
            );
          })}
        </article>

        <article className="admin-card">
          <h2 className="admin-card__title">Runtime health</h2>
          <div className="admin-service-grid">
            {Object.entries(runtimeHealth.services).map(([serviceName, serviceState]) => (
              <div key={serviceName} className={`admin-service-pill admin-service-pill--${serviceState}`}>
                <span>{serviceName}</span>
                <strong>{serviceState}</strong>
              </div>
            ))}
          </div>
          <div className="admin-meta-list">
            <div className="admin-meta-row">
              <span>Source</span>
              <strong>{runtimeHealth.sourceKind}</strong>
            </div>
            <div className="admin-meta-row">
              <span>Disk free</span>
              <strong>{runtimeHealth.diskFreeMb} MB</strong>
            </div>
            <div className="admin-meta-row">
              <span>Memory pressure</span>
              <strong>{runtimeHealth.memoryPressure}</strong>
            </div>
            <div className="admin-meta-row">
              <span>Snapshot updated</span>
              <strong>{formatDateTime(runtimeHealth.updatedAt)}</strong>
            </div>
          </div>
        </article>

        <article className="admin-card">
          <h2 className="admin-card__title">Recent audit log</h2>
          <div className="admin-log-list">
            {auditLogs.map((logItem) => (
              <div key={logItem.logId} className="admin-log-row">
                <div>
                  <strong>{logItem.actionCode}</strong>
                  <p>{logItem.entityType} • {logItem.entityKey ?? "n/a"}</p>
                </div>
                <div>
                  <strong>{logItem.resultCode}</strong>
                  <p>{formatDateTime(logItem.occurredAt)}</p>
                </div>
              </div>
            ))}
          </div>
        </article>
      </section>
    </div>
  );
}
