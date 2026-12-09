import { expect, test } from "vitest";
import { checkControls, checkStyles } from "../scripts/check-ui-styles.mjs";

test("color policy permits named grid areas and rejects named colors in paint", () => {
  const css = ".panel { grid-area: chocolate; background: chocolate; }";
  expect(checkStyles(css, "styles/page.css")).toEqual([
    "styles/page.css:1: use a semantic color token instead of chocolate",
  ]);
});

test("control policy rejects feature tabs and selects but keeps primitives and selectors", () => {
  const source = '<div role="tablist">\n<button role="tab" />\n<select />\n{query(\'[role="tab"]\')}';
  expect(checkControls(source, "pages/page.tsx")).toEqual([
    "pages/page.tsx:1: use SettingsTabs instead of a feature tab or tablist",
    "pages/page.tsx:2: use SettingsTabs instead of a feature tab or tablist",
    "pages/page.tsx:3: use Picker instead of a native select",
  ]);
  expect(checkControls(source, "components/primitives/tabs.tsx")).toEqual([]);
});
