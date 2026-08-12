import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { ProfileHeroViewModel } from "@portfolio/modules/profile";
import type { PortfolioContent } from "@portfolio/shared-types";
import { AppRouter } from "./router";

/** Рендерит публичный router с минимальными данными: неизвестный маршрут не читает profile payload. */
function renderPublicRoute(pathname: string): string {
  return renderToStaticMarkup(
    <MemoryRouter initialEntries={[pathname]}>
      <AppRouter
        localeCode="ru"
        regionalLocale="ru"
        content={{} as PortfolioContent}
        heroViewModel={{} as ProfileHeroViewModel}
        projectCards={[]}
        focusNotFoundHeading={false}
        onSpeakSummary={vi.fn()}
        onExploreProjects={vi.fn()}
      />
    </MemoryRouter>,
  );
}

describe("AppRouter", () => {
  it("показывает 404 для неизвестного URL", () => {
    expect(renderPublicRoute("/fff")).toContain("Такой страницы нет");
  });
});
