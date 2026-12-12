import { test, expect } from "./settings-fixture";

test.use({ settingsScenario: { locale: "en", recordingSetup: true } });

test("home: opening setup keeps the warning until the missing key is saved", async ({ page }) => {
  const card = page.getByRole("region", { name: "Dictation needs attention" });
  await expect(card).toBeVisible();
  await expect(page.getByText("Fix the items below to start dictating.")).toBeVisible();
  await expect(card.getByRole("heading", { name: /shortcut is not working/ })).toBeVisible();
  const missingKey = card.getByRole("heading", { name: "Add an API key for transcription" });
  const dialog = page.getByRole("dialog");
  const fix = card.getByRole("button", { name: /Connect (Gemini|OpenAI)|Fix setup/ });
  const provider = dialog.getByRole("combobox", { name: "Cloud service" });
  await expect(missingKey).toBeVisible();
  await fix.click();
  await expect(provider).toContainText("Gemini");
  await page.keyboard.press("Escape");
  await expect(missingKey).toBeVisible();

  for (const [stage, service] of [["transcription", "Gemini"], ["rewriting", "OpenAI"]]) {
    const warning = card.getByRole("heading", { name: `Add an API key for ${stage}` });
    await expect(warning).toBeVisible();
    await fix.click();
    await expect(provider).toContainText(service);
    await dialog.getByLabel("API key", { exact: true }).fill("fixture-only");
    await expect(dialog.getByText("Key configured", { exact: true })).toHaveCount(0);
    await dialog.getByRole("button", { name: "Validate and save key" }).click();
    await expect(dialog.getByText("Key configured", { exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(warning).toHaveCount(0);
  }
  await expect(fix).toHaveCount(0);
  await card.getByRole("button", { name: "Change shortcut" }).click();
  const shortcut = dialog.getByRole("button", { name: "Record / stop", exact: true });
  await shortcut.click();
  await page.getByRole("textbox", { name: "New shortcut" }).press("Control+B");
  await expect(shortcut).toHaveAccessibleDescription("Ctrl+B");
  await expect(dialog.getByText(/Unavailable shortcuts/)).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(card).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  await expect(card).toHaveCount(0);
});
