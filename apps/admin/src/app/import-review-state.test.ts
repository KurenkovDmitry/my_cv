import { describe, expect, it } from "vitest";
import type { ImportCandidateFieldReview, ImportCandidateSummary } from "@portfolio/shared-types";
import {
  createCandidateFieldDrafts,
  findSensitiveImportFieldPaths,
  reconcileCandidateSectionSelections,
} from "./import-review-state";

const candidate: ImportCandidateSummary = {
  importCandidateId: "candidate-1",
  parseStatus: "parsed",
  contentSchemaVersion: "portfolio.v1",
  createdAt: "2026-08-12T10:00:00Z",
  createdByActor: "test-admin",
  reviewSummary: {
    replaceableSections: ["profile", "experience"],
    warningsCount: 0,
    canReplaceFully: false,
  },
};

const reviewField: ImportCandidateFieldReview = {
  path: "/profile/title/ru",
  section: "profile",
  label: "ru",
  operation: "set",
  changeKind: "changed",
  hasCurrentValue: true,
  hasCandidateValue: true,
  currentValue: "Текущее значение",
  candidateValue: "Новое значение",
  canMerge: false,
};

describe("import review state", () => {
  it("не выбирает разделы нового кандидата без явного решения администратора", () => {
    expect(reconcileCandidateSectionSelections({}, [candidate])).toEqual({ "candidate-1": [] });
  });

  it("сохраняет только ранее выбранные и доступные разделы", () => {
    expect(
      reconcileCandidateSectionSelections(
        { "candidate-1": ["profile", "legal"] },
        [candidate],
      ),
    ).toEqual({ "candidate-1": ["profile"] });
  });

  it("создаёт полевой review с безопасным default keep-current", () => {
    expect(createCandidateFieldDrafts([reviewField], String)).toEqual({
      "/profile/title/ru": {
        decision: "keep_current",
        editorValue: "Новое значение",
      },
    });
  });

  it("отделяет контактные поля для дополнительного подтверждения", () => {
    expect(
      findSensitiveImportFieldPaths([
        "/experience/@job/title/ru",
        "/profile/contacts/@email/value",
        "/profile/messengers/@telegram/value",
        "/profile/address/city",
        "/profile/links/@private/href",
      ]),
    ).toEqual([
      "/profile/contacts/@email/value",
      "/profile/messengers/@telegram/value",
      "/profile/address/city",
      "/profile/links/@private/href",
    ]);
  });
});
