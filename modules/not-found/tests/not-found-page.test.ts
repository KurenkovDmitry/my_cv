import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { NotFoundPage } from "../index";

/** Рендерит страницу 404 внутри router-контекста без браузерного DOM. */
function renderNotFoundPage(localeCode: "ru" | "en"): string {
  return renderToStaticMarkup(
    createElement(
      MemoryRouter,
      { initialEntries: ["/missing"] },
      createElement(NotFoundPage, { localeCode }),
    ),
  );
}

describe("NotFoundPage", () => {
  it("рендерит русское сообщение и безопасные ссылки возврата", () => {
    const markup = renderNotFoundPage("ru");

    expect(markup).toContain("Такой страницы нет");
    expect(markup).toContain('href="/"');
    expect(markup).toContain('href="/projects"');
    expect(markup).toContain('src="/media/crying-man.svg"');
  });

  it("рендерит английский вариант без изменения структуры", () => {
    const markup = renderNotFoundPage("en");

    expect(markup).toContain("This page does not exist");
    expect(markup).toContain("Return home");
    expect(markup).toContain("View projects");
  });
});
