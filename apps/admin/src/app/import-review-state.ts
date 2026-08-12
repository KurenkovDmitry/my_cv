import type { ImportCandidateFieldReview, ImportCandidateSummary } from "@portfolio/shared-types";

const SENSITIVE_IMPORT_PATH_PREFIXES = [
  "/profile/contacts",
  "/profile/email",
  "/profile/phone",
  "/profile/messengers",
  "/profile/address",
  "/profile/links",
  "/profile/social",
] as const;

const SENSITIVE_PROFILE_PATH_FRAGMENTS = [
  "contact",
  "email",
  "phone",
  "messenger",
  "telegram",
  "whatsapp",
  "address",
  "link",
  "social",
] as const;

export interface CandidateFieldDraft {
  decision: "keep_current" | "replace" | "merge" | "skip";
  editorValue: string;
}

/**
 * Сохраняет только ранее выбранные и всё ещё доступные разделы кандидата.
 *
 * Новый кандидат намеренно получает пустой выбор: импорт не должен изменять
 * данные, пока администратор явно не подтвердил конкретные разделы.
 */
export function reconcileCandidateSectionSelections(
  currentSelections: Record<string, string[]>,
  candidateItems: ImportCandidateSummary[],
): Record<string, string[]> {
  const nextSelections: Record<string, string[]> = {};

  for (const candidateItem of candidateItems) {
    const availableSections = candidateItem.reviewSummary.replaceableSections;
    const currentCandidateSelection = currentSelections[candidateItem.importCandidateId] ?? [];
    nextSelections[candidateItem.importCandidateId] = currentCandidateSelection.filter((sectionName) =>
      availableSections.includes(sectionName),
    );
  }

  return nextSelections;
}

/**
 * Создаёт редактируемое состояние полевого review с безопасным выбором «оставить текущее».
 */
export function createCandidateFieldDrafts(
  reviewFields: ImportCandidateFieldReview[],
  formatValue: (value: unknown) => string,
): Record<string, CandidateFieldDraft> {
  return Object.fromEntries(
    reviewFields.map((reviewField) => [
      reviewField.path,
      {
        decision: "keep_current",
        editorValue: formatValue(reviewField.candidateValue),
      },
    ]),
  );
}

/** Возвращает выбранные пути контактных данных, требующие отдельного подтверждения. */
export function findSensitiveImportFieldPaths(fieldPaths: string[]): string[] {
  return fieldPaths.filter((fieldPath) => {
    const normalizedPath = fieldPath.toLowerCase();
    if (!normalizedPath.startsWith("/profile/")) {
      return false;
    }

    return (
      SENSITIVE_IMPORT_PATH_PREFIXES.some((pathPrefix) => normalizedPath.startsWith(pathPrefix)) ||
      SENSITIVE_PROFILE_PATH_FRAGMENTS.some((pathFragment) => normalizedPath.includes(pathFragment))
    );
  });
}
