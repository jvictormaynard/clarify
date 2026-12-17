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
    const meeting = () => publish({ event: "meeting-status", state: { status: "recording", id: "m1", level: .3, duration: assistant.job ? 9 : 0, assistant } });
    Object.assign(window, {
      windowCalls, calls,
      nextMeeting: () => publish({ event: "meeting-status", state: {
        status: "recording", id: "m2", duration: 1, assistant: { ...assistant, job: null },
      } }),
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
        onWindow(listener: (event: string) => void) {
          window.addEventListener("dock", event => listener((event as CustomEvent).detail));
          return () => {};
        },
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
  const wave = await dock.locator(".pill-meter").elementHandle();
  const pointer = (inside: boolean) => page.evaluate(detail =>
    window.dispatchEvent(new CustomEvent("dock", { detail })), inside ? "pointer-enter" : "pointer-leave");
  const timer = dock.getByRole("button", { name: "Meetings", exact: true });
  const field = dock.getByRole("textbox", { name: "Ask about this meeting" });
  const stop = dock.getByRole("button", { name: "Stop meeting recording" });
  await expect(timer).toHaveText("00:00");
  await expect(dock.getByRole("button")).toHaveCount(1);
  // Finish the initial idle-to-recording transition before measuring hover.
  const settle = () => dock.locator(".pill-frame").evaluate(async frame => {
    await Promise.all(frame.getAnimations().map(animation => animation.finished));
  });
  await settle();
  const position = await timer.boundingBox();
  await pointer(true);
  await expect(field).toBeVisible();
  await expect(field).toHaveCSS("cursor", "default");
  await expect(stop).toHaveCSS("cursor", "default");
  await expect(field).toHaveAttribute("placeholder", "Ask Clarify…");
  await expect(field).not.toBeFocused();
  expect(await focusCalls()).toEqual([]);
  await expect(stop).toBeVisible();
  await settle();
  expect(await timer.boundingBox()).toEqual(position);
  await pointer(false);
  await expect(dock.getByRole("button")).toHaveCount(1);
  await timer.focus();
  await page.keyboard.press("Tab");
  await expect(field).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(stop).toBeFocused();
  await pointer(true);
  const input = await field.elementHandle();
  await field.click();
  await pointer(false);
  expect(await input?.evaluate(node => node.isConnected)).toBe(true);
  await expect(timer).toHaveText("");
  await expect(field).toBeFocused();
  expect(await focusCalls()).toEqual([true]);
  // Opening the composer must not reset the recent samples on the meter.
  expect(await wave?.evaluate(node => node.isConnected)).toBe(true);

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
  await expect(log.getByRole("button", { name: "Copy answer" })).toHaveCount(1);
  await expect(log.locator("strong")).toHaveText("Friday");
  await expect(timer).toHaveText("");
  // The card asks the host for room above the pill; the pill never asks for Add to notes.
  await expect.poll(() => page.evaluate(() => (window as unknown as { windowCalls: [string, unknown][] }).windowCalls
    .filter(([method]) => method === "assistantHeight").at(-1)?.[1] as number)).toBeGreaterThan(100);
  await expect(log.getByRole("button", { name: "Add to notes" })).toHaveCount(0);

  await field.focus();
  await page.keyboard.press("Escape");
  await expect(log).toBeHidden();
  await expect(timer).toHaveText("00:09");
  await expect(field).toHaveCount(0);
  expect((await focusCalls()).at(-1)).toBe(false);
  await expect.poll(() => page.evaluate(() => (window as unknown as { windowCalls: [string, unknown][] }).windowCalls
    .filter(([method]) => method === "assistantHeight").at(-1)?.[1])).toBe(0);
  await pointer(true);
  await field.focus();
  await page.keyboard.type("Next");
  await expect(field).toHaveValue("Next");
  await expect(dock).toHaveAttribute("data-asking", "true");
  await field.press("Escape");
  await expect(dock).toHaveAttribute("data-asking", "false");
  await expect(field).not.toBeFocused();
  await field.click();
  await expect(field).toHaveValue("Next");
  await field.press("Escape");
  expect(await wave?.evaluate(node => node.isConnected)).toBe(true);
  await expect(timer).toHaveText("00:09");

  // Electron can restore focus to the timer as the window becomes passive.
  await timer.focus();
  await pointer(false);
  await expect(field).toHaveCount(0);

  // A compact field must not append the new question to another meeting's draft.
  await pointer(true);
  await page.evaluate(() => (window as unknown as { nextMeeting: () => void }).nextMeeting());
  await expect(timer).toHaveText("00:01");
  await field.focus();
  await page.keyboard.type("New question");
  await expect(field).toHaveValue("New question");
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
      requestScreen: () => {
        assistant = { ...assistant, job: null, notice: { meetingId: "m1", promptId: "next", code: "assistant_screen_consent" } };
        meeting();
      },
      clarifyDesktop: {
        subscribe(listener: typeof publish) { publish = listener; return () => {}; },
        ready: async () => { publish({ event: "workflow", state: { surface: "idle", uiLanguage: "en", language: "en" } }); meeting(); },
        onWindow: () => () => {},
        call: async (_channel: string, method: string, args: unknown[]) => {
          calls.push([method, args]);
          if (method === "assistantHistory") return [];
          if (method === "assistantConsent" && args[0] === "screen|openai|api.openai.com") {
            assistant = { ...assistant, notice: null };
            meeting();
          }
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

  await page.evaluate(() => (window as unknown as { requestScreen: () => void }).requestScreen());
  const screen = page.getByRole("alertdialog", { name: "Allow screenshots for OpenAI?" });
  await expect(screen).toContainText("press the shortcut again");
  await screen.getByRole("button", { name: "Allow" }).click();
  await expect(screen).toBeHidden();
  const calls = await page.evaluate(() => (window as unknown as { calls: [string, unknown[]][] }).calls);
  expect(calls.filter(([method]) => method === "assistantConsent").at(-1)?.[1]).toEqual(["screen|openai|api.openai.com"]);
  expect(calls.filter(([method]) => method === "assistantPrompt")).toHaveLength(1);
});

test("a shortcut answer counts down after it finishes, pauses on hover and then closes", async ({ page }) => {
  await page.addInitScript(() => {
    let publish: (message: unknown) => void;
    // Like the preload, every subscriber gets window events (the dock listens too).
    const windowListeners = new Set<(event: string) => void>();
    const job = (status: string, origin: string) => ({ meetingId: "m1", requestId: "r1", origin, question: "What should I say next?", status,
      text: Array.from({ length: 60 }, () => "word").join(" "), error: "", durationMs: 900 });
    let assistant: Record<string, unknown> = { route: { provider: "openai", model: "llama", label: "Local", local: true, key: "local|127.0.0.1", consented: true },
      job: job("streaming", "shortcut"), revision: 1, prompts: [] };
    const meeting = () => publish({ event: "meeting-status", state: { status: "recording", id: "m1", level: .3, assistant } });
    Object.assign(window, {
      setJob: (status: string, origin: string) => { assistant = { ...assistant, job: job(status, origin), revision: 2 }; meeting(); },
      hover: (event: string) => windowListeners.forEach(listener => listener(event)),
      clarifyDesktop: {
        subscribe(listener: typeof publish) { publish = listener; return () => {}; },
        ready: async () => { publish({ event: "workflow", state: { surface: "idle", uiLanguage: "en", language: "en" } }); meeting(); },
        onWindow: (listener: (event: string) => void) => { windowListeners.add(listener); return () => windowListeners.delete(listener); },
        // Python saves the question first and the answer when it ends.
        call: async (_channel: string, method: string) => method === "assistantHistory"
          ? (assistant.revision as number) > 1 ? [{ seq: 1, role: "user", text: "What should I say next?", status: "done", error: "", provider: "", model: "", createdAt: 0 },
          { seq: 2, role: "assistant", text: "Hello.", status: "done", error: "", provider: "", model: "", createdAt: 0 }] : [{ seq: 1, role: "user", text: "What should I say next?", status: "done", error: "", provider: "", model: "", createdAt: 0 }]
          : null,
        window: async () => {},
      },
    });
  });
  type Test = { setJob: (status: string, origin: string) => void; hover: (event: string) => void };
  await page.setViewportSize({ width: 660, height: 600 });
  await page.goto("/?surface=pill");
  const card = page.locator(".pill-assistant-card");
  const bar = page.locator(".pill-assistant-countdown");
  await expect(card).toBeVisible();
  // No countdown while the answer streams.
  await expect(bar).toHaveCount(0);
  await page.evaluate(() => (window as unknown as Test).setJob("done", "shortcut"));
  await expect(bar).toHaveCount(1);
  const animation = () => bar.evaluate(element => {
    const [running] = element.getAnimations();
    return { state: running.playState, rate: running.playbackRate, duration: running.effect!.getTiming().duration };
  });
  // 60 words: 10 s plus 4 s.
  expect((await animation()).duration).toBe(14_000);
  await page.evaluate(() => (window as unknown as Test).hover("pointer-enter"));
  expect((await animation()).state).toBe("paused");
  // Near the end, leaving gives the reader 5 s, not the 1 s that was left.
  await bar.evaluate(element => { element.getAnimations()[0].currentTime = 13_000; });
  await page.evaluate(() => (window as unknown as Test).hover("pointer-leave"));
  expect(await animation()).toMatchObject({ state: "running", rate: 0.2 });
  await bar.evaluate(element => element.getAnimations()[0].finish());
  await expect(card).toBeHidden();
});

test("a typed answer never counts down", async ({ page }) => {
  await page.addInitScript(() => {
    let publish: (message: unknown) => void;
    const assistant = { route: { provider: "openai", model: "llama", label: "Local", local: true, key: "local|127.0.0.1", consented: true },
      job: { meetingId: "m1", requestId: "r1", origin: "typed", question: "Hi?", status: "done", text: "Hello.", error: "", durationMs: 900 },
      revision: 1, prompts: [] };
    Object.assign(window, { clarifyDesktop: {
      subscribe(listener: typeof publish) { publish = listener; return () => {}; },
      ready: async () => {
        publish({ event: "workflow", state: { surface: "idle", uiLanguage: "en", language: "en" } });
        publish({ event: "meeting-status", state: { status: "recording", id: "m1", level: .3, assistant } });
      },
      onWindow: () => () => {},
      call: async (_channel: string, method: string) => method === "assistantHistory" ? [{ seq: 1, role: "user", text: "Hi?", status: "done", error: "", provider: "", model: "", createdAt: 0 },
          { seq: 2, role: "assistant", text: "Hello.", status: "done", error: "", provider: "", model: "", createdAt: 0 }] : null,
      window: async () => {},
    } });
  });
  await page.setViewportSize({ width: 660, height: 600 });
  await page.goto("/?surface=pill");
  await expect(page.locator(".pill-assistant-card")).toBeVisible();
  await expect(page.locator(".pill-assistant-countdown")).toHaveCount(0);
});

test("the assistant keeps typing focus and respects Escape while a question is in flight", async ({ page }) => {
  await page.addInitScript(() => {
    let publish: (message: unknown) => void;
    let acknowledge: () => void;
    const assistant = {
      route: { provider: "openai", model: "fake", label: "Local", local: true, key: "fake", consented: true },
      job: null as object | null, revision: 0,
    };
    const update = () => publish({ event: "meeting-status", state: {
      id: "call", status: "recording", duration: 7200, level: 0, assistant,
    } });
    Object.assign(window, {
      reply: (text: string) => {
        assistant.job = { meetingId: "call", requestId: "late", origin: "typed", question: "First?", status: "streaming", text };
        update();
        acknowledge();
      },
      clarifyDesktop: {
        subscribe(listener: typeof publish) { publish = listener; return () => {}; },
        ready: async () => { publish({ event: "workflow", state: { surface: "idle", uiLanguage: "en" } }); update(); },
        onWindow(listener: (event: string) => void) {
          window.addEventListener("hover", () => listener("pointer-enter"));
          return () => {};
        },
        window: async () => {},
        call: async (_channel: string, method: string) => {
          if (method === "assistantHistory") return [];
          if (method === "assistantAsk") {
            await new Promise<void>(resolve => { acknowledge = resolve; });
            return { requestId: "late" };
          }
        },
      },
    });
  });
  await page.setViewportSize({ width: 660, height: 600 });
  await page.goto("/?surface=pill");
  await expect(page.getByText("2:00:00")).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event("hover")));
  const field = page.getByRole("textbox");
  await field.click();
  await field.fill("First?");
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(field).toBeFocused();
  await expect(field).toHaveValue("");
  await expect(page.getByRole("status")).toHaveText("Thinking…");
  await field.press("Escape");
  const reply = (text: string) => page.evaluate(value => (window as unknown as { reply: (s: string) => void }).reply(value), text);
  await reply("It starts at noon.");
  await expect(field).toHaveValue("");
  const log = page.getByRole("log");
  await expect(log).toHaveCount(0);
  await field.click();
  await expect(log).toContainText("It starts at noon.");
  await expect(field).toBeFocused();
  await field.fill("Where?");
  await reply("It starts at noon. ".repeat(120));
  await expect(field).toHaveValue("Where?");
  // Wait for React to render the overflow before simulating a reader scrolling up.
  await expect.poll(() => log.evaluate(node => node.scrollTop)).toBeGreaterThan(0);
  await log.evaluate(node => { node.scrollTop = 0; node.dispatchEvent(new Event("scroll")); });
  await reply("It starts at noon. ".repeat(140) + "More details.");
  await expect(log).toContainText("More details.");
  expect(await log.evaluate(node => node.scrollTop)).toBe(0);
  await page.getByRole("button", { name: "Hide conversation" }).click();
  await expect(log).toHaveCount(0);
  await expect(field).toBeFocused();
  await page.getByRole("button", { name: "Show conversation" }).click();
  await expect(log).toBeVisible();
  await expect(field).toBeFocused();
  await field.press("Escape");
  await field.click();
  await expect(field).toHaveValue("Where?");
  await expect(log).toBeVisible();
});
