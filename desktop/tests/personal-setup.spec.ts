import { test, expect } from "./settings-fixture";
import { navigate } from "./settings-navigation";
import { mkdir, writeFile } from "node:fs/promises";
test.use({ settingsScenario: { onboarding: true, locale: "en" }, video: { mode: "on", size: { width: 1040, height: 760 } } });
async function advance(page: import("@playwright/test").Page, label = "Continue") {
  const setup = page.locator(".personal-setup");
  const step = await setup.count() ? await setup.getAttribute("data-step") : null;
  await page.getByRole("button", { name: label, exact: true }).click();
  if (step) await expect(setup).not.toHaveAttribute("data-step", step);
}
test("personal setup preserves choices, verifies assets, practices and finishes at the transcript", async ({ page }, testInfo) => {
  const evidence = process.env.CLARIFY_TEST_ARTIFACTS_DIR || testInfo.outputPath("evidence");
  await mkdir(evidence, { recursive: true });
  const start = performance.now();
  await page.screenshot({ animations: "disabled", path: `${evidence}/welcome.png` });
  await page.setViewportSize({ width: 640, height: 480 });
  const languages = page.locator(".setup-languages");
  const english = languages.getByRole("button", { name: "English" });
  await expect(page.getByRole("button", { name: "Continue", exact: true })).toBeInViewport({ ratio: 1 });
  await english.hover();
  await page.mouse.wheel(0, 100);
  await expect(english).toHaveAttribute("aria-pressed", "true");
  await english.focus();
  await page.keyboard.press("ArrowUp");
  await expect(english).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(languages.getByRole("button", { name: "Português" })).toBeFocused();
  await expect(english).toHaveAttribute("aria-pressed", "true");
  for (const language of ["Português", "Español", "Deutsch", "Русский", "English"]) {
    const choice = languages.getByRole("button", { name: language, exact: true });
    await choice.click();
    await expect(choice).toHaveAttribute("aria-pressed", "true");
    await page.reload();
    await expect(choice).toHaveAttribute("aria-pressed", "true");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(640);
    if (language === "Deutsch" || language === "Русский") {
      const german = language === "Deutsch";
      await advance(page, german ? "Weiter" : "Продолжить");
      await expect(page.getByRole("checkbox", { name: german ? "Text diktieren" : "Диктовать текст" })).toBeVisible();
      await advance(page, german ? "Zurück" : "Назад");
    }
  }
  await advance(page);
  await advance(page, "Back");
  await expect(english).toHaveAttribute("aria-pressed", "true");
  await advance(page);
  await expect(page.getByRole("button", { name: "Sync across devices" })).toHaveCount(0);
  await page.getByRole("checkbox", { name: "Dictate text" }).check();
  await advance(page);
  await expect(page.getByRole("radio", { name: "Only on this computer" })).toBeChecked();
  await advance(page);
  await expect(page.getByRole("heading", { name: "Prepare dictation" })).toBeFocused();
  await expect(page.getByRole("button", { name: "Try dictation" })).toBeInViewport();
  await page.getByRole("combobox", { name: "Spoken language", exact: true }).click();
  await page.getByRole("option", { name: "Portuguese", exact: true }).click();
  await expect(page.getByText("Recommended", { exact: true })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Speech model" })).toContainText("Whisper");
  await expect(page.getByRole("button", { name: "Try dictation", exact: true })).toBeEnabled();
  await page.screenshot({ animations: "disabled", path: `${evidence}/recommendation.png` });
  await page.getByRole("button", { name: "Model details", exact: true }).click();
  const model = page.getByRole("combobox", { name: "Speech model", exact: true });
  await expect(page.getByText(/150\.0 MiB maximum download/)).toBeVisible();
  await page.getByRole("button", { name: "Model details", exact: true }).click();
  for (const [name, id] of [
    [/Parakeet/, "parakeet-v3-int8"],
    [/Granite/, "granite-5-turboctc"],
    [/Turbo q5/, "ggml-turbo-q5"],
    [/Nemotron/, "nemotron-3.5-streaming"],
  ] as const) {
    await model.click();
    await expect(page.getByRole("option", { name: /Whisper Small|Whisper Medium/ })).toHaveCount(0);
    await page.getByRole("option", { name }).click();
    await expect.poll(async () => {
      const state = await page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
      return state.localModelIds[state.localProfileIndex];
    }).toBe(id);
    await expect(model).toBeEnabled();
    await model.focus();
    await page.keyboard.press("ArrowDown");
    await expect(page.getByRole("option", { name })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(model).toBeFocused();
    for (const width of [1040, 820, 640]) {
      await page.setViewportSize({ width, height: 760 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      await page.screenshot({ animations: "disabled", path: `${evidence}/speech-${id}-${width}.png` });
    }
  }
  await model.click();
  await page.getByRole("option", { name: /Base/ }).click();
  await expect(page.getByRole("button", { name: "Try dictation", exact: true })).toBeEnabled();
  let rejectedBrowse = false;
  const rejectBusyBrowse = async (route: import("@playwright/test").Route) => {
    const { method, args } = route.request().postDataJSON();
    if (method !== "personalSetupCommand" || args[0] !== "prepare_speech" || rejectedBrowse) return route.fallback();
    rejectedBrowse = true;
    return route.fulfill({ json: { error: "Model verification is still running." } });
  };
  await page.route("**/__test_rpc", rejectBusyBrowse);
  await page.getByRole("button", { name: "Try dictation", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Model verification is still running.");
  await expect(page.locator(".personal-setup")).toHaveAttribute("data-step", "speech");
  await page.unroute("**/__test_rpc", rejectBusyBrowse);
  await advance(page, "Set up editing");
  await page.getByRole("button", { name: "Back", exact: true }).click();
  await expect(model).toContainText("Base");
  await advance(page, "Set up editing");
  const subscription = page.getByRole("radio", { name: /Use my AI subscription/ });
  await expect(subscription).toBeEnabled();
  await subscription.focus();
  await page.keyboard.press("Home");
  await expect(page.getByRole("radio", { name: /Keep my words/ })).toHaveAttribute("aria-checked", "true");
  await page.screenshot({ animations: "disabled", path: `${evidence}/choice.png` });
  for (const width of [1040, 820, 640]) {
    await page.setViewportSize({ width, height: 760 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    await page.screenshot({ animations: "disabled", path: `${evidence}/install-${width}.png` });
  }
  await advance(page, "Try dictation");
  await expect(page.locator(".onboarding-composer")).toBeVisible();
  const state = await page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
  expect(state.onboardingRequired).toBe(false);
  expect(state.accountState.signedIn).toBe(false);
  expect(state.personalSetupState.language).toBe("pt");
  expect(state.language).not.toBe("pt");
  await page.evaluate(() => (window as any).__testSettings({ method: "practiceCommand", args: ["start"] }));
  await page.evaluate(() => (window as any).__testSettings({ method: "practiceCommand", args: ["stop"] }));
  await expect(page.getByRole("heading", { name: "Your dictation is ready" })).toBeVisible();
  await page.screenshot({ animations: "disabled", path: `${evidence}/practice.png` });
  await advance(page, "Finish");
  await expect(page.getByRole("heading", { name: "History" })).toBeVisible();
  await navigate(page, "System");
  await page.getByRole("combobox", { name: "App language", exact: true }).click();
  await page.getByRole("option", { name: "Português", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "Idioma do aplicativo", exact: true })).toContainText("Português");
  const updated = await page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
  expect(updated.uiLanguage).toBe("pt");
  expect(updated.language).toBe(state.language);
  await writeFile(`${evidence}/ui-timing.json`, JSON.stringify({ fixtureFlowMilliseconds: performance.now() - start, resources: await page.evaluate(() => performance.getEntriesByType("resource").map(entry => { const item = entry as PerformanceResourceTiming; return { path: new URL(item.name).pathname, durationMilliseconds: item.duration, transferBytes: item.transferSize }; })), viewport: [1040, 820, 640], note: "Fake audio, installed fixture assets, local Python controller. No provider or model latency claim." }, null, 2));
});
test("purpose checkboxes preserve both choices on Back and allow meetings alone", async ({ page }) => {
  await page.setViewportSize({ width: 640, height: 480 });
  await advance(page);
  const next = page.getByRole("button", { name: "Continue", exact: true });
  const dictation = page.getByRole("checkbox", { name: "Dictate text" });
  const meetings = page.getByRole("checkbox", { name: "Record a meeting" });
  await expect(next).toBeDisabled();
  await expect(next).toBeInViewport({ ratio: 1 });
  await page.getByText("Dictate text", { exact: true }).click();
  await expect(dictation).toBeChecked();
  await meetings.press("Space");
  await expect(meetings).toBeChecked();
  await advance(page);
  await advance(page);
  await expect(page.getByRole("heading", { name: "Prepare dictation" })).toBeVisible();
  await advance(page, "Back");
  await advance(page, "Back");
  await expect(dictation).toBeChecked();
  await expect(meetings).toBeChecked();
  await dictation.uncheck();
  await meetings.uncheck();
  await expect(next).toBeDisabled();
  await meetings.check();
  await advance(page, "Back");
  await advance(page);
  await expect(meetings).toBeChecked();
  await expect(dictation).not.toBeChecked();
  await advance(page);
  await next.click();
  await expect(page.getByRole("button", { name: "Meetings", exact: true })).toHaveAttribute("aria-current", "page");
  await expect(page.locator(".onboarding-composer")).toHaveCount(0);
});

test("iPhone setup loads sign-in options once and keeps email and guest access in place", async ({ page }) => {
  let requests = 0;
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/__test_rpc", async route => {
    const { method, args } = route.request().postDataJSON();
    if (method === "accountCommand" && args[0] === "load-social-providers") {
      requests++;
      await gate;
    }
    await route.fallback();
  });
  const email = page.getByRole("button", { name: "Continue with email" });
  const guest = page.getByRole("button", { name: "Continue without an account", exact: true });
  try {
    await advance(page);
    await page.getByRole("checkbox", { name: "Dictate text" }).check();
    await advance(page);
    expect(requests).toBe(0);
    await page.getByRole("radio", { name: /iPhone/ }).click();
    await expect.poll(() => requests).toBe(1);
    await advance(page);
    await expect(email).toBeEnabled();
    await expect(guest).toBeEnabled();
    await expect(page.getByRole("button", { name: "Continue with Google" })).toHaveCount(0);
    const positions = async () => Promise.all([email, guest].map(async button => (await button.boundingBox())!.y));
    const before = await positions();
    release();
    await expect(page.getByRole("button", { name: "Continue with Google" })).toBeEnabled();
    expect(await positions()).toEqual(before);
    await advance(page, "Back");
    await advance(page);
    await expect(page.getByRole("button", { name: "Continue with Google" })).toBeEnabled();
    expect(requests).toBe(1);
  } finally { release(); }
});

test("iPhone setup separates the App Store from pairing and lets guests continue without an account", async ({ page }) => {
  await page.setViewportSize({ width: 640, height: 480 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await advance(page);
  await page.getByRole("checkbox", { name: "Dictate text" }).check();
  await advance(page);
  const phone = page.getByRole("radio", { name: /iPhone/ });
  await page.getByRole("radio", { name: "Only on this computer" }).press("ArrowRight");
  await expect(phone).toBeChecked();
  await expect(phone).toBeFocused();
  const card = page.locator(".device-choice").filter({ has: phone });
  await expect.soft(card).toHaveCSS("outline-style", "none");
  await expect.soft(card.locator(".device-title")).toHaveCSS("text-decoration-line", "none");
  await expect(page.getByRole("button", { name: "Continue", exact: true })).toBeInViewport({ ratio: 1 });
  await advance(page);
  const download = page.getByRole("img", { name: /QR code to download/ });
  await expect(download).toBeVisible();
  await expect(page.getByText(/uploads meetings saved as a guest/)).toBeVisible();
  await expect(page.getByText(/Guest dictation history and audio stay on this device/)).toBeVisible();
  const details = page.getByRole("button", { name: "What syncs?" });
  await details.click();
  const sync = page.getByRole("dialog", { name: "What syncs?" });
  await expect(sync.getByText(/meetings saved while signed out, including transcripts, notes and summaries/)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(details).toBeFocused();
  await advance(page, "Back");
  await expect(phone).toBeChecked();
  await advance(page);
  const guest = page.getByRole("button", { name: "Continue without an account", exact: true });
  await expect(page.getByRole("button", { name: /Wi-Fi/i })).toHaveCount(0);
  await expect(guest).toBeInViewport({ ratio: 1 });
  await advance(page, "Continue without an account");
  await advance(page, "Back");
  await expect(download).toBeVisible();
  await advance(page, "Continue without an account");
  await advance(page, "Try dictation");
  await page.getByRole("button", { name: "Skip practice" }).click();
  const pairing = page.getByRole("dialog", { name: "Connect your iPhone" });
  await expect(pairing).toBeVisible();
  await expect(download).toHaveCount(0);
  const snapshot = () => page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
  expect((await snapshot()).computerState.enabled).toBe(false);
  const enable = pairing.getByRole("button", { name: "Enable access and generate QR code" });
  const defer = pairing.getByRole("button", { name: "Not now" });
  await expect(pairing.getByRole("button")).toHaveCount(2);
  await expect(defer).toBeInViewport({ ratio: 1 });
  const primary = (await enable.boundingBox())!;
  const secondary = (await defer.boundingBox())!;
  expect(secondary.width).toBe(primary.width);
  expect(secondary.y).toBeGreaterThanOrEqual(primary.y + primary.height);
  await enable.click();
  const qr = pairing.getByRole("img", { name: "QR code to pair your iPhone" });
  await expect(qr).toBeVisible();
  await page.evaluate(() => (window as any).__testSettings({ method: "testComputer", args: ["paired"] }));
  const success = page.getByRole("dialog", { name: "Fixture iPhone is connected." });
  await expect(success).toBeVisible();
  await expect(success.getByRole("img")).toHaveCount(0);
  await success.getByRole("button", { name: "Done" }).click();
  await expect(success).toHaveCount(0);
  expect((await snapshot()).accountState.signedIn).toBe(false);
});

test("a new login never reuses a code from a different address", async ({ page }, testInfo) => {
  await advance(page);
  await page.getByRole("checkbox", { name: "Dictate text" }).check();
  await advance(page);
  await page.getByRole("radio", { name: /iPhone/ }).click();
  await advance(page);
  await page.getByRole("button", { name: "Continue with email" }).click();
  const email = page.getByRole("textbox", { name: "Email", exact: true });
  const code = page.getByRole("textbox", { name: "Code received by email" });
  const address = "aleksandra.wisniewska.kowalczyk+conference@northwindindustriesholdings.example.test";
  await expect(email).toBeFocused();
  await expect(page.getByRole("img", { name: /QR code to download/ })).toHaveCount(0);
  await expect(page.getByText(/10 minutes/)).toBeVisible();
  await email.fill(address);
  await page.getByRole("button", { name: "Send code", exact: true }).click();
  await expect(code).toBeEnabled();
  await expect.soft(code).toBeFocused();
  await expect(page.getByText(address, { exact: true })).toBeVisible();
  await expect(page.getByText(/Wi-Fi|uploads meetings|10 minutes|What syncs\?/i)).toHaveCount(0);
  await expect(page.getByRole("img", { name: /QR code to download/ })).toHaveCount(0);
  await expect(page.locator("main").getByRole("button")).toHaveCount(2);
  for (const width of [640, 820, 1040]) {
    await page.setViewportSize({ width, height: 520 });
    const form = page.locator(".account-sign-in");
    expect.soft(await form.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
    expect.soft(await page.locator("main").evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
    await expect(page.getByRole("button", { name: "Confirm code" })).toBeInViewport({ ratio: 1 });
    await page.screenshot({ animations: "disabled", path: testInfo.outputPath(`code-${width}.png`) });
  }
  await code.fill("321654");
  await page.getByRole("button", { name: "Back", exact: true }).click();
  await expect(email).toHaveValue(address);
  await expect(email).toBeFocused();
  await email.fill("corrected@example.test");
  await page.getByRole("button", { name: "Send code", exact: true }).click();
  await expect(code).toHaveValue("");
  await expect(page.getByRole("button", { name: "Confirm code" })).toBeDisabled();
  await code.fill("000000");
  await code.press("Enter");
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(code).toHaveValue("");
  await expect(code).toBeFocused();
});

test("meetings alone can defer iPhone pairing without enabling access", async ({ page }) => {
  await advance(page);
  await page.getByRole("checkbox", { name: "Record a meeting" }).check();
  await advance(page);
  await page.getByRole("radio", { name: /iPhone/ }).click();
  await advance(page);
  await page.getByRole("button", { name: "Continue without an account" }).click();
  await page.getByRole("button", { name: "Not now" }).click();
  await expect(page.getByRole("button", { name: "Meetings", exact: true })).toHaveAttribute("aria-current", "page");
  expect(await page.evaluate(async () => (await (window as any).__testSettings({ method: "snapshot", args: [] })).computerState.enabled)).toBe(false);
});

test.describe("missing assets", () => {
  test.use({ settingsScenario: { onboarding: true, locale: "en", personalMissing: true } });
  test("completion cannot bypass backend verification", async ({ page }, testInfo) => {
    const evidence = process.env.CLARIFY_TEST_ARTIFACTS_DIR || testInfo.outputPath("evidence");
    await mkdir(evidence, { recursive: true });
    await page.evaluate(() => (window as any).__testSettings({ method: "personalSetupCommand", args: ["complete", JSON.stringify({ language: "auto", speechModelId: "ggml-base", textProvider: "none", textModelId: "" })] }));
    await expect(page.getByRole("alert")).toContainText("Install and verify");
    await page.setViewportSize({ width: 640, height: 520 });
    await page.screenshot({ animations: "disabled", path: `${evidence}/missing-model-error.png` });
    const state = await page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
    expect(state.onboardingRequired).toBe(true);
  });
});

test.describe("installation", () => {
  test.use({ settingsScenario: { onboarding: true, locale: "en", personalInstall: true } });
  test("a manual selection shows its requirements before download", async ({ page }) => {
    await advance(page);
    await page.getByRole("checkbox", { name: "Dictate text" }).check();
    await advance(page);
    await advance(page);
    const model = page.locator(".personal-setup").getByRole("combobox", { name: "Speech model" });
    await expect(model).toContainText("Whisper Turbo q5");
    await model.click();
    await page.getByRole("option", { name: /Base/ }).click();
    await expect(model).toContainText("Base");
    await advance(page, "Review download");
    await expect(page.getByRole("button", { name: "Download and install", exact: true })).toBeEnabled();
    await expect(page.getByRole("listitem").filter({ hasText: /maximum download/ })).toBeVisible();
    await expect(page.getByRole("listitem").filter({ hasText: /free disk/ })).toBeVisible();
  });

  test("install progress can be cancelled and retried before completion", async ({ page }, testInfo) => {
    const evidence = process.env.CLARIFY_TEST_ARTIFACTS_DIR || testInfo.outputPath("evidence");
    await mkdir(evidence, { recursive: true });
    await advance(page);
    await page.getByRole("checkbox", { name: "Dictate text" }).check();
    await advance(page);
    await advance(page);
    await expect(page.getByRole("combobox", { name: "Speech model" })).toContainText("Whisper Turbo q5");
    await page.getByRole("button", { name: "Model details" }).click();
    await expect(page.getByText(/RTX 3070 Ti.*8 GiB/)).toBeVisible();
    await page.getByRole("button", { name: "Model details" }).click();
    await expect(page.getByText(/1495 MiB of RAM is free now/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Review download", exact: true })).toBeInViewport();
    await page.screenshot({ animations: "disabled", path: `${evidence}/jota-recommendation-fixture.png` });
    await advance(page, "Review download");
    await page.getByRole("button", { name: "Download and install", exact: true }).click();
    await expect(page.getByRole("progressbar", { name: "Prepare your first dictation", exact: true })).toBeVisible();
    await page.screenshot({ animations: "disabled", path: `${evidence}/install-progress.png` });
    await page.getByRole("button", { name: "Cancel", exact: true }).click();
    await expect(page.getByRole("progressbar", { name: "Prepare your first dictation", exact: true })).toBeHidden();
    await expect(page.getByRole("button", { name: "Try dictation", exact: true })).toBeHidden();
    await page.getByRole("button", { name: "Download and install", exact: true }).click();
    await expect(page.getByRole("progressbar", { name: "Prepare your first dictation", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Try dictation", exact: true }).click();
    await expect(page.locator(".onboarding-composer")).toBeVisible();
    const snapshot = () => page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
    await expect.poll(async () => (await snapshot()).localAsrStatus).toBe("installed");
    await page.evaluate(async () => {
      const rpc = (window as any).__testSettings;
      await rpc({ method: "selectWorkflow", args: ["transcription"] });
      await rpc({ method: "refreshRouteModels", args: [] });
    });
    await expect.poll(async () => (await snapshot()).routeModelOptions.map((item: { id: string }) => item.id))
      .toEqual(["ggml-turbo-q5"]);
  });
});


test.describe("personal text catalogs", () => {
  test.use({ settingsScenario: { onboarding: true, locale: "en", personalCatalog: true, personalRuntimeMissing: true } });
  test("ChatGPT and OpenCode use discovered rewriting models and save a separate speech route", async ({ page }, testInfo) => {
    const evidence = process.env.CLARIFY_TEST_ARTIFACTS_DIR || testInfo.outputPath("evidence");
    await mkdir(evidence, { recursive: true });
    await advance(page);
    await page.getByRole("checkbox", { name: "Dictate text" }).check();
    await advance(page);
    await page.getByRole("radio", { name: /iPhone/ }).click();
    await advance(page);
    await page.getByRole("button", { name: "Continue with email", exact: true }).click();
    await page.getByRole("textbox", { name: "Email", exact: true }).fill("onboarding@example.test");
    await page.getByRole("button", { name: "Send code", exact: true }).click();
    await page.getByRole("textbox", { name: "Code received by email", exact: true }).fill("123456");
    await page.getByRole("button", { name: "Confirm code", exact: true }).click();
    await expect(page.getByRole("status").filter({ hasText: "onboarding@example.test" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "You’re signed in" })).toBeFocused();
    await page.screenshot({ animations: "disabled", path: `${evidence}/clarify-account-signed-in.png` });
    await advance(page);
    await expect(page.getByRole("heading", { name: "Prepare dictation" })).toBeFocused();
    await advance(page, "Set up editing");
    // The page refreshes the account by itself. The choices must stay available.
    const setAccountBusy = (value: boolean) => page.evaluate(async busy => {
      const { accountState } = await (window as any).__testSettings({ method: "snapshot", args: [] });
      (window as any).__testDesktop.state({ event: "settings", state: { accountState: { ...accountState, busy } } });
    }, value);
    await setAccountBusy(true);
    await expect(page.getByRole("button", { name: "Back", exact: true })).toBeDisabled();
    await expect(page.getByRole("radio", { name: /Use my AI subscription/ })).toBeEnabled();
    await setAccountBusy(false);
    await page.getByRole("radio", { name: /Use my AI subscription/ }).click();
    await advance(page);
    await expect(page.getByRole("combobox", { name: "Rewriting model", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Continue", exact: true })).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "Connect your AI subscription" })).toBeVisible();
    await expect(page.getByText("OpenCode free models", { exact: true })).toHaveCount(0);
    await page.screenshot({ animations: "disabled", path: `${evidence}/subscription.png` });
    await page.getByRole("button", { name: "Connect", exact: true }).click();
    await page.getByRole("button", { name: "Continue with ChatGPT", exact: true }).click();
    await page.getByRole("button", { name: "Got it", exact: true }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Continue", exact: true }).click();
    await expect(page.getByRole("dialog", { includeHidden: true })).toHaveCount(0);
    const model = page.getByRole("combobox", { name: "Rewriting model", exact: true });
    await model.click();
    await expect(page.getByRole("option", { name: "First account model", exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(model).toBeFocused();
    await page.screenshot({ animations: "disabled", path: `${evidence}/chatgpt-connected.png` });
    await page.getByRole("button", { name: "Back", exact: true }).click();
    await page.getByRole("radio", { name: /Use free models/ }).click();
    await page.screenshot({ animations: "disabled", path: `${evidence}/rewriting-choices.png` });
    await advance(page);
    await expect(page.getByRole("heading", { name: "Choose a free rewriting model" })).toBeVisible();
    await expect(page.getByText("ChatGPT subscription", { exact: true })).toHaveCount(0);
    await page.screenshot({ animations: "disabled", path: `${evidence}/free-models.png` });
    await page.getByRole("button", { name: "Install and connect OpenCode", exact: true }).click();
    await expect(page.getByText("OpenCode free models", { exact: true })).toBeVisible();
    await model.click();
    await page.getByRole("option", { name: "opencode/fixture-free-b", exact: true }).click();
    await page.screenshot({ animations: "disabled", path: `${evidence}/rewriting-model-picker.png` });
    await page.getByRole("button", { name: "Back", exact: true }).click();
    await advance(page);
    await expect(model).toContainText("opencode/fixture-free-b");
    await advance(page, "Try dictation");
    await expect(page.locator(".onboarding-composer")).toBeVisible();
    await advance(page, "Skip practice");
    const pairing = page.getByRole("dialog", { name: "Connect your iPhone" });
    await expect(pairing.getByRole("button", { name: "Enable access and generate QR code" })).toBeEnabled();
    await pairing.getByRole("button", { name: "Not now" }).click();
    await expect(pairing).toHaveCount(0);
    await navigate(page, "General");
    await advance(page, "Practice dictation");
    const tone = page.getByRole("combobox", { name: "Tone", exact: true });
    await tone.click();
    await page.getByRole("option", { name: "Formal", exact: true }).click();
    await expect(tone).toContainText("Formal");
    await page.screenshot({ animations: "disabled", path: `${evidence}/customization.png` });
    await page.reload();
    const state = await page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
    expect(state.onboardingRequired).toBe(false);
    expect(state.dictationWritingStyle).toBe("formal");
    expect(state.accountState.signedIn).toBe(true);
    const saved = state.personalSetupState.textOptions.find((option: any) => option.id === "opencode");
    expect(saved.modelId).toBe("opencode/fixture-free-b");
    await page.evaluate(() => (window as any).__testSettings({ method: "selectWorkflow", args: ["rewrite"] }));
    const rewrite = await page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
    expect([rewrite.routeProviderId, rewrite.routeModelId]).toEqual(["opencode", "opencode/fixture-free-b"]);
    await page.evaluate(() => (window as any).__testSettings({ method: "selectWorkflow", args: ["transcription"] }));
    const speech = await page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
    expect([speech.routeProviderId, speech.routeModelId]).toEqual(["local_asr", "ggml-base"]);
  });
});

test.describe("resumed subscription setup", () => {
  test.use({ settingsScenario: { onboarding: true, locale: "en", personalCatalog: true, personalConnected: true } });
  test("a connected subscription can load its catalog after restart without another sign-in", async ({ page }) => {
    await advance(page);
    await page.getByRole("checkbox", { name: "Dictate text" }).check();
    await advance(page);
    await advance(page);
    await advance(page, "Set up editing");
    await page.getByRole("radio", { name: /Use my AI subscription/ }).click();
    await advance(page);
    await expect(page.getByRole("combobox", { name: "Rewriting model", exact: true })).toHaveCount(0);
    await page.getByRole("button", { name: "Manage", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("button", { name: "Continue with ChatGPT", exact: true })).toHaveCount(0);
    await dialog.getByRole("button", { name: "Refresh ChatGPT models", exact: true }).click();
    await expect(dialog.getByRole("button", { name: "Refresh ChatGPT models", exact: true })).toBeEnabled();
    await dialog.getByRole("button", { name: "Continue", exact: true }).click();
    await expect(dialog).toBeHidden();
    const model = page.getByRole("combobox", { name: "Rewriting model", exact: true });
    const speed = page.getByRole("combobox", { name: "Model speed", exact: true });
    await expect(model).toContainText("First account model");
    await expect(speed).toHaveCount(0);
    await model.click();
    await page.getByRole("option", { name: "Second account model", exact: true }).click();
    await expect(speed).toHaveText("Standard");
    await speed.click();
    await page.getByRole("option", { name: "Ultrafast", exact: true }).click();
    await expect(speed).toHaveText("Ultrafast");
    await expect(page.getByRole("button", { name: "Try dictation", exact: true })).toBeEnabled();
  });
});

test.describe("optional text setup recovery", () => {
  test.use({ settingsScenario: { onboarding: true, locale: "pt", personalCatalogError: true } });
  test("provider errors can be retried or skipped, and API drafts do not block plain dictation", async ({ page }, testInfo) => {
    const evidence = process.env.CLARIFY_TEST_ARTIFACTS_DIR || testInfo.outputPath("evidence");
    await mkdir(evidence, { recursive: true });
    await page.setViewportSize({ width: 720, height: 640 });
    await advance(page, "Continuar");
    await page.getByRole("checkbox", { name: "Ditar texto" }).check();
    await advance(page, "Continuar");
    await advance(page, "Continuar");
    await advance(page, "Configurar edição");
    await page.getByRole("radio", { name: /Usar modelos gratuitos/ }).click();
    await advance(page, "Continuar");
    await page.getByRole("button", { name: "Consultar modelos gratuitos", exact: true }).click();
    await expect(page.getByRole("alert")).toContainText("Não foi possível consultar os modelos do OpenCode");
    await expect(page.getByRole("combobox", { name: "Modelo de reescrita", exact: true })).toHaveCount(0);
    await page.screenshot({ animations: "disabled", path: `${evidence}/opencode-error-pt.png` });
    await page.getByRole("button", { name: "Voltar", exact: true }).click();
    await page.getByRole("radio", { name: /Usar chave de API ou servidor local/ }).click();
    await advance(page, "Continuar");
    await expect(page.getByRole("alert")).toHaveCount(0);
    await page.getByRole("button", { name: "Mais provedores", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("textbox", { name: "Buscar provedores", exact: true }).fill("OpenAI");
    await expect(dialog.getByRole("button", { name: "Gemini", exact: true })).toHaveCount(0);
    await page.screenshot({ animations: "disabled", path: `${evidence}/more-providers.png` });
    await dialog.getByRole("textbox", { name: "Buscar provedores", exact: true }).fill("Groq");
    await dialog.getByRole("button", { name: "Groq", exact: true }).click();
    await page.getByLabel("Chave de API", { exact: true }).fill("fixture-unsaved-groq-key");
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Voltar", exact: true }).click();
    await expect(page.getByRole("radio", { name: /Usar chave de API ou servidor local/ })).toHaveAttribute("aria-checked", "true");
    await advance(page, "Continuar");
    await page.getByRole("button", { name: "Conectar", exact: true }).click();
    await expect(dialog.getByRole("heading", { name: "Groq", exact: true })).toBeVisible();
    await expect(page.getByLabel("Chave de API", { exact: true })).toHaveValue("fixture-unsaved-groq-key");
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Mais provedores", exact: true }).click();
    await dialog.getByRole("textbox", { name: "Buscar provedores", exact: true }).fill("OpenAI");
    await dialog.getByRole("button", { name: "OpenAI", exact: true }).click();
    await expect(page.getByRole("textbox", { name: "Endpoint", exact: true })).toBeHidden();
    await page.getByRole("button", { name: "Usar um servidor local ou outro endereço", exact: true }).click();
    await expect(page.getByRole("textbox", { name: "Endpoint", exact: true })).toBeVisible();
    for (const width of [640, 820, 1040]) {
      await page.setViewportSize({ width, height: 640 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      await page.screenshot({ animations: "disabled", path: `${evidence}/api-connection-${width}-pt.png` });
    }
    await page.getByLabel("Chave de API", { exact: true }).fill("fixture-invalid-key");
    await page.getByRole("button", { name: "Validar e salvar chave", exact: true }).click();
    await expect(dialog.getByRole("alert")).toContainText("Invalid API key.");
    await page.keyboard.press("Escape");
    await advance(page, "Continuar sem edição");
    await expect(page.locator(".onboarding-composer")).toBeVisible();
  });
});

test.describe("Mac without a local speech runtime", () => {
  test.use({ settingsScenario: { onboarding: true, locale: "en", cloudSpeechSetup: true } });
  test("opens model settings from first-run dictation setup", async ({ page }) => {
    await advance(page);
    await page.getByRole("checkbox", { name: "Dictate text" }).check();
    await page.getByRole("checkbox", { name: "Record a meeting" }).check();
    await advance(page);
    await advance(page);
    await expect(page.getByRole("heading", { name: "Set up transcription" })).toBeFocused();
    await expect(page.getByText(/Whisper|Download and install/)).toHaveCount(0);
    await page.getByRole("button", { name: "Models and services", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Audio transcription", exact: true })).toBeVisible();
    await expect(page.locator(".personal-setup")).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(page.getByRole("button", { name: "Meetings", exact: true })).toHaveAttribute("aria-current", "page");
  });
});
