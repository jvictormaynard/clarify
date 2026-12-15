import { expect, type Locator, type Page } from "@playwright/test";

export const settingsDialog = (page: Page) => page.getByRole("dialog", { name: /^(Configurações|Settings|Ajustes)$/ });

export async function openDisclosure(page: Page, name: string) {
  const trigger = page.getByRole("button", { name, exact: true });
  await trigger.click();
  await expect(trigger).toHaveAttribute("aria-expanded", "true");
  const panel = page.locator(`[id="${await trigger.getAttribute("aria-controls")}"]`);
  await expect(panel).not.toHaveAttribute("data-starting-style");
  await expect.poll(() => panel.evaluate(element => element.getAnimations().filter(animation => animation.playState === "running").length)).toBe(0);
}

// The panel slides when it opens and again when its text arrives. A click in that
// time can press one element and release on another, and the browser then sends
// no click. The entry is ready when the panel is as tall as its loaded content.
export async function openHistoryEntry(page: Page, row: Locator) {
  await row.getByRole("button", { name: "Abrir textos", exact: true }).click();
  const trigger = row.getByRole("button", { name: "Fechar textos", exact: true });
  const panel = page.locator(`[id="${await trigger.getAttribute("aria-controls")}"]`);
  await expect.poll(() => panel.evaluate(element => {
    const [outer, inner] = [element, element.firstElementChild!].map(item => Math.round(item.getBoundingClientRect().height));
    return !element.querySelector(".history-text-reader [role=status]") && outer > 0 && outer === inner;
  })).toBe(true);
}

export function settingsSectionLabel(section: string) {
  const aliases: Record<string, string> = { Geral: "Ditado", Sistema: "Aplicativo", Sobre: "Aplicativo", Privacidade: "Dados e privacidade", "Conta Clarify": "Conta", General: "Dictation", System: "App", About: "App", Privacy: "Data & Privacy", "Clarify account": "Account", Privacidad: "Datos y privacidad", "Cuenta Clarify": "Cuenta" };
  return aliases[section] ?? section;
}

export async function openSettings(page: Page, section: string) {
  await expect(page.locator("main .page-content")).toBeVisible({ timeout: 30000 });
  await expect(page.locator(".settings-dialog[data-ending-style]")).toHaveCount(0);
  const dialog = settingsDialog(page);
  if (!await dialog.isVisible()) {
    await page.getByRole("button", { name: /^(Configurações|Settings|Ajustes)$/ }).click();
  }

  await expect(dialog.getByRole("navigation")).toBeVisible();
  const selector = dialog.locator(".settings-switcher [role=combobox]");
  if (await selector.isVisible()) {
    await selector.click();
    await page.getByRole("option", { name: settingsSectionLabel(section), exact: true }).click();
  } else await dialog.getByRole("button", { name: settingsSectionLabel(section), exact: true }).click();
  return dialog;
}

export async function closeSettings(page: Page) {
  const dialog = settingsDialog(page);
  if (await dialog.isVisible()) {
    await dialog.getByRole("button", { name: /^(Fechar|Close|Cerrar)$/ }).click();
    await expect(dialog).toBeHidden();
  }
}

export async function navigate(page: Page, destination: string) {
  await expect(page.locator("main .page-content")).toBeVisible({ timeout: 30000 });
  if (["Ditado", "Dictation", "Dictado", "Geral", "Sistema", "Dispositivos", "Modelos e serviços", "Atalhos", "Privacidade", "Conta Clarify",
    "General", "System", "Devices", "Dispositivos", "Models and services", "Shortcuts", "Privacy", "Clarify account", "Cuenta Clarify"].includes(destination)) {
    await openSettings(page, destination);
  } else {
    await closeSettings(page);
    const name = destination === "Histórico" ? "Início" : destination === "History" ? "Home" : destination;
    const language = await page.evaluate(() => document.documentElement.lang) as "pt" | "en" | "es";
    const group = workspaceGroupFor(name, language);
    await page.locator("aside nav").getByRole("button", { name: group ?? name, exact: true }).click();
    if (group) {
      const tab = page.locator(".page-tabs").getByRole("button", { name, exact: true });
      if (await tab.getAttribute("aria-current") !== "page") await tab.click();
      await expect(tab).toHaveAttribute("aria-current", "page");
    }
  }
}

// Workspace pages that live as tabs inside a sidebar group, in each interface language.
const workspaceGroups: Record<string, string> = {
  Dicionário: "Biblioteca", Snippets: "Biblioteca", Estilo: "Escrita", Ações: "Escrita",
  Dictionary: "Library", Style: "Writing", Actions: "Writing",
  Diccionario: "Biblioteca", Acciones: "Escritura",
};
// "Snippets" and "Estilo" share a spelling across languages, so the locale resolves their group.
export function workspaceGroupFor(name: string, language: "pt" | "en" | "es" = "pt") {
  if (name === "Snippets") return language === "en" ? "Library" : "Biblioteca";
  if (name === "Estilo") return language === "es" ? "Escritura" : "Escrita";
  return workspaceGroups[name];
}

export async function openModelsPanel(page: Page, tab: string, language = "pt") {
  const dialog = settingsDialog(page);
  if (!await dialog.locator(".model-heading").isVisible() &&
      !await dialog.getByRole("heading", { level: 2, name: /^(Modelos e serviços|Models and services)$/ }).isVisible()) {
    await openSettings(page, language === "en" ? "Models and services" : "Modelos e serviços");
  }
  const label = ({"Dictation cleanup": "Dictation editing", "Revisão do ditado": "Edição do ditado", "Services and local models": "Cloud services", "Serviços e modelos locais": "Serviços na nuvem"} as Record<string, string>)[tab] ?? tab;
  const task = dialog.getByRole("button", { name: label, exact: true });
  const title = dialog.locator(".model-heading h2").filter({ hasText: label });
  if (!await title.isVisible()) {
    if (await dialog.locator(".model-heading").isVisible()) await dialog.getByRole("button", { name: /^(Back|Voltar)$/ }).click();
    await task.click();
  }
  await expect(title).toBeVisible();
  return dialog.locator(".settings-dialog-content");
}

export async function openReviewSettings(page: Page, language = "pt") {
  await openModelsPanel(page, language === "en" ? "Dictation cleanup" : "Revisão do ditado", language);
  const disclosure = page.getByRole("button", { name: language === "en" ? "Review instructions" : "Instruções da revisão", exact: true });
  if (await disclosure.getAttribute("aria-expanded") !== "true") await openDisclosure(page, (await disclosure.innerText()).trim());
  await expect(page.getByRole("textbox", { name: language === "en" ? "Instructions" : "Instruções", exact: true })).toBeVisible();
}

export async function openTranscriptionSettings(page: Page, language = "pt") {
  return openModelsPanel(page, language === "en" ? "Audio transcription" : "Transcrição de áudio", language);
}

/** The level-one title a workspace page shows: its group for grouped pages. */
export function workspaceTitle(name: string, language: "pt" | "en" | "es" = "pt") {
  if (name === "Início" || name === "Home" || name === "Inicio") return language === "en" ? "History" : language === "es" ? "Historial" : "Histórico";
  return workspaceGroupFor(name, language) ?? name;
}
