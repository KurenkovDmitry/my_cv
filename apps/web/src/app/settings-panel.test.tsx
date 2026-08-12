import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { SettingsPanel, type VisualPreferences } from "./settings-panel";

const visualPreferences: VisualPreferences = {
  colorPreference: "system",
  ambientLight: false,
  pointerEdges: true,
  scrollUnroll: true,
};

/** Рендерит открытую панель для проверки доступных конкретной теме эффектов. */
function renderSettingsPanel(themeId: string): string {
  return renderToStaticMarkup(
    <SettingsPanel
      open
      localeCode="ru"
      themeId={themeId}
      preferences={visualPreferences}
      onClose={vi.fn()}
      onThemeChange={vi.fn()}
      onPreferencesChange={vi.fn()}
    />,
  );
}

describe("SettingsPanel", () => {
  it("показывает разворачивание при прокрутке только для папирусной темы", () => {
    expect(renderSettingsPanel("papyrus-scroll")).toContain("Разворачивание при прокрутке");
    expect(renderSettingsPanel("engineering-blueprint")).not.toContain("Разворачивание при прокрутке");
  });
});
