import { expect, test } from "@playwright/test";

test("the recording pill asks, consents inline, streams and gives focus back on Escape", async ({ page }) => {
  await page.addInitScript(() => {
    let publish: (message: unknown) => void;
    const windowCalls: [string, unknown][] = [];
    const calls: [string, unknown[]][] = [];
    let history: object[] = [];
    let assistant = {
      route: { provider: "openai", model: "gpt", label: "OpenAI", local: false, key: "openai|api.openai.com", consented: false },
      job: null as null | object, revision: 0,
    };
    const meeting = () => publish({ event: "meeting-status", state: { status: "recording", id: "m1", level: .3, assistant } });
    Object.assign(window, {
      windowCalls, calls,
      streamAnswer: (text: string, status = "streaming") => {
        assistant = { ...assistant, job: { meetingId: "m1", requestId: "r1", question: "What did Ana decide?", status, text, error: "", durationMs: 1200 } };
        if (status === "done") {
          history = [...history, { seq: 2, role: "assistant", text, status: "done", error: "", provider: "openai", model: "gpt", createdAt: 0 }];
          assistant = { ...assistant, revision: assistant.revision + 1 };
        }
        meeting();
      },
      clarifyDesktop: {
        subscribe(listener: typeof publish) { publish = listener; return () => {}; },
        ready: async () => { publish({ event: "workflow", state: { surface: "idle", uiLanguage: "en", language: "en" } }); meeting(); },
        onWindow: () => () => {},
        call: async (channel: string, method: string, args: unknown[]) => {
          calls.push([method, args]);
          if (method === "assistantHistory") return history;
          if (method === "assistantConsent") {
            assistant = { ...assistant, route: { ...assistant.route, consented: true } };
            meeting();
          }
          if (method === "assistantAsk") {
            history = [{ seq: 1, role: "user", text: args[1], status: "done", error: "", provider: "", model: "", createdAt: 0 }];
            assistant = { ...assistant, revision: assistant.revision + 1 };
            (window as unknown as { streamAnswer: (text: string) => void }).streamAnswer("");
            return { requestId: "r1" };
          }
          return null;
        },
        window: async (method: string, value: unknown) => { windowCalls.push([method, value]); },
      },
    });
  });
  const focusCalls = () => page.evaluate(() =>
    (window as unknown as { windowCalls: [string, unknown][] }).windowCalls.filter(([method]) => method === "assistantFocus").map(([, value]) => value));
  await page.setViewportSize({ width: 660, height: 600 });
  await page.goto("/?surface=pill");
  const dock = page.locator(".workflow-pill");
  await dock.getByRole("button", { name: "Meeting assistant" }).click();
  const field = page.getByRole("textbox", { name: "Ask about this meeting" });
  await expect(field).toBeFocused();
  expect(await focusCalls()).toEqual([true]);

  // A cloud route asks inside the card, because the pill has no room for a dialog.
  await field.fill("What did Ana decide?");
  await field.press("Enter");
  const consent = page.getByRole("alertdialog", { name: "Send this meeting to OpenAI?" });
  await expect(consent).toBeVisible();
  await consent.getByRole("button", { name: "Send", exact: true }).click();
  await expect.poll(() => page.evaluate(() => (window as unknown as { calls: [string, unknown[]][] }).calls
    .filter(([method]) => method === "assistantConsent" || method === "assistantAsk").map(([method]) => method)))
    .toEqual(["assistantConsent", "assistantAsk"]);

  const log = page.getByRole("log", { name: "Meeting assistant" });
  await page.evaluate(() => (window as unknown as { streamAnswer: (text: string) => void }).streamAnswer("Ana moved the launch to **Fri"));
  await expect(log).toContainText("Ana moved the launch to Fri");
  await page.evaluate(() => (window as unknown as { streamAnswer: (text: string, status: string) => void })
    .streamAnswer("Ana moved the launch to **Friday**.", "done"));
  await expect(log.getByText("Done in 1.2 s")).toBeVisible();
  await expect(log.locator("strong")).toHaveText("Friday");
  // The card asks the host for room above the pill; the pill never asks for Add to notes.
  await expect.poll(() => page.evaluate(() => (window as unknown as { windowCalls: [string, unknown][] }).windowCalls
    .filter(([method]) => method === "assistantHeight").at(-1)?.[1] as number)).toBeGreaterThan(100);
  await expect(log.getByRole("button", { name: "Add to notes" })).toHaveCount(0);

  await field.focus();
  await page.keyboard.press("Escape");
  await expect(log).toBeHidden();
  await expect(field).toHaveCount(0);
  expect((await focusCalls()).at(-1)).toBe(false);
  await expect.poll(() => page.evaluate(() => (window as unknown as { windowCalls: [string, unknown][] }).windowCalls
    .filter(([method]) => method === "assistantHeight").at(-1)?.[1])).toBe(0);
  await expect(dock.getByRole("button", { name: "Meeting assistant" })).toBeVisible();
});

test("a shortcut that needs consent asks for it in the pill card and then asks the prompt", async ({ page }) => {
  await page.addInitScript(() => {
    let publish: (message: unknown) => void;
    const calls: [string, unknown[]][] = [];
    let assistant: Record<string, unknown> = {
      route: { provider: "openai", model: "gpt", label: "OpenAI", local: false, key: "openai|api.openai.com", consented: false },
      job: null, revision: 0, prompts: [{ id: "next", label: "What should I say next?" }],
      notice: { meetingId: "m1", promptId: "next", code: "assistant_consent" },
    };
    const meeting = () => publish({ event: "meeting-status", state: { status: "recording", id: "m1", level: .3, assistant } });
    Object.assign(window, {
      calls,
      clarifyDesktop: {
        subscribe(listener: typeof publish) { publish = listener; return () => {}; },
        ready: async () => { publish({ event: "workflow", state: { surface: "idle", uiLanguage: "en", language: "en" } }); meeting(); },
        onWindow: () => () => {},
        call: async (_channel: string, method: string, args: unknown[]) => {
          calls.push([method, args]);
          if (method === "assistantHistory") return [];
          if (method === "assistantPrompt") {
            assistant = { ...assistant, notice: null, revision: 1,
              job: { meetingId: "m1", requestId: "r1", origin: "typed", question: "What should I say next?", status: "streaming", text: "", error: "", durationMs: null } };
            meeting();
            return { requestId: "r1" };
          }
          return null;
        },
        window: async () => {},
      },
    });
  });
  await page.setViewportSize({ width: 660, height: 600 });
  await page.goto("/?surface=pill");
  const consent = page.getByRole("alertdialog", { name: "Send this meeting to OpenAI?" });
  await expect(consent).toBeVisible();
  await consent.getByRole("button", { name: "Send", exact: true }).click();
  await expect.poll(() => page.evaluate(() => (window as unknown as { calls: [string, unknown[]][] }).calls
    .filter(([method]) => method === "assistantConsent" || method === "assistantPrompt")))
    .toEqual([["assistantConsent", ["openai|api.openai.com"]], ["assistantPrompt", ["m1", "next"]]]);
  await expect(page.getByRole("log", { name: "Meeting assistant" }).getByText("What should I say next?")).toBeVisible();
});
