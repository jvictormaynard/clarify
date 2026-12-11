import { test, expect } from "./settings-fixture";

test.use({ settingsScenario: { locale: "en", recordingSetup: true } });

test("home: shows what blocks dictation and fixes it in one step", async ({ page }) => {
  const card = page.getByRole("region", { name: "Dictation needs attention" });
  await expect(card).toBeVisible();
  await expect(page.getByText("Fix the items below to start dictating.")).toBeVisible();
  await expect(card.getByRole("heading", { name: "Add an API key for transcription" })).toBeVisible();
  await expect(card.getByRole("heading", { name: /shortcut is not working/ })).toBeVisible();
  // The first problem has the one primary action.
  await card.getByRole("button", { name: "Fix setup" }).click();
  await expect(card.getByRole("heading", { name: "Add an API key for transcription" })).toHaveCount(0);
  await card.getByRole("button", { name: "Change shortcut" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
});
