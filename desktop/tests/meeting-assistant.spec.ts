import { expect, test, type Page } from "@playwright/test";
import type { AssistantRoute, Meeting, MeetingState } from "../src/meetings/bridge";
import type { DesktopMessage } from "../src/platform";

const meeting: Meeting = {
  id: "synthetic", title: "Launch review", createdAt: 0, updatedAt: 0,
  startedAt: 0, duration: 760, status: "recording", source: "system",
  error: "", hasSummary: false, notes: "Agenda", summary: "", segments: [],
};

async function open(page: Page, route: AssistantRoute | null, detail: Partial<Meeting> = {}) {
  const state: MeetingState = {
    supported: true, setupReady: true, installStage: null, installProgress: 0,
    active: meeting, partial: "", generating: null, summaryAvailable: false, summaryPending: null,
    summaryError: null, summaryRevision: 0, libraryRevision: 0, error: "", loopback: true,
    assistant: { route, job: null, revision: 0, prompts: [{ id: "summary", label: "Summarize so far" }, { id: "next", label: "What should I say next?" }] },
  };
  await page.addInitScript(({ meeting, state }) => {
    type Call = { method: string; args: unknown[] };
    const calls: Call[] = [];
    const listeners = new Set<(message: DesktopMessage) => void>();
    let detail = meeting;
    let status = state;
    let history: { seq: number; role: string; text: string; status: string; error: string; provider: string; model: string; createdAt: number }[] = [];
    let showWindow: (event: string, value?: string) => void;
    const publish = (assistant: Partial<NonNullable<MeetingState["assistant"]>>) => {
      status = { ...status, assistant: { ...status.assistant!, ...assistant } };
      listeners.forEach(listener => listener({ event: "meetings", state: status }));
    };
    const message = (role: string, text: string) => ({
      seq: history.length + 1, role, text, status: "done", error: "", provider: "openai", model: "gpt", createdAt: 0,
    });
    Object.assign(window, {
      assistantCalls: calls,
      assistantStream: (text: string) => publish({ job: { ...status.assistant!.job!, text } }),
      assistantPhase: (done: number, total: number) => publish({ job: { ...status.assistant!.job!, phase: "summarizing", progress: [done, total] } }),
      assistantFinish: () => {
        const job = status.assistant!.job!;
        history = [...history, message("assistant", job.text)];
        publish({ job: { ...job, status: "done", durationMs: 1800 }, revision: status.assistant!.revision + 1 });
      },
    });
    window.clarifyDesktop = {
      call: async <T,>(_channel: string, method: string, args: unknown[] = []) => {
        calls.push({ method, args });
        if (method === "get") return detail as T;
        if (method === "save") {
          detail = { ...detail, ...(args[1] as Partial<Meeting>) };
          return detail as T;
        }
        if (method === "assistantHistory") return history as T;
        if (method === "assistantConsent") {
          publish({ route: { ...status.assistant!.route!, consented: true } });
          return undefined as T;
        }
        if (method === "assistantPrompt") {
          const label = status.assistant!.prompts!.find(prompt => prompt.id === args[1])!.label;
          history = [...history, message("user", label)];
          publish({
            job: { meetingId: meeting.id, requestId: "r2", question: label, status: "streaming", text: "", error: "", durationMs: null },
            revision: status.assistant!.revision + 1,
          });
          return { requestId: "r2" } as T;
        }
        if (method === "assistantAsk") {
          history = [...history, message("user", args[1] as string)];
          publish({
            job: { meetingId: meeting.id, requestId: "r1", question: args[1] as string, status: "streaming", text: "", error: "", durationMs: null },
            revision: status.assistant!.revision + 1,
          });
          return { requestId: "r1" } as T;
        }
        if (method === "copy" || method === "assistantStop" || method === "window") return undefined as T;
        return status as T;
      },
      subscribe: listener => { listeners.add(listener); return () => listeners.delete(listener); },
      onWindow: listener => { showWindow = listener; return () => {}; },
      window: async (name: string) => { calls.push({ method: "window", args: [name] }); },
      ready: async () => {
        showWindow("meeting-locale", "en");
        showWindow("meeting-editor", meeting.id);
      },
    };
  }, { meeting: { ...meeting, ...detail }, state });
  await page.goto("/?surface=meeting");
}

const calls = (page: Page) => page.evaluate(() =>
  (window as unknown as { assistantCalls: { method: string; args: unknown[] }[] }).assistantCalls);

test("asks after cloud consent, streams the answer and adds it to notes", async ({ page }) => {
  await open(page, { provider: "openai", model: "gpt", label: "OpenAI", local: false, key: "openai|api.openai.com", consented: false });
  const field = page.getByRole("textbox", { name: "Ask about this meeting" });
  await field.fill("When is the launch?");
  await expect(field).toHaveCSS("cursor", "default");
  await field.press("Enter");

  const consent = page.getByRole("dialog", { name: "Send this meeting to OpenAI?" });
  await expect(consent).toContainText("does not use another service");
  await consent.getByRole("button", { name: "Send", exact: true }).click();
  await expect(consent).toBeHidden();
  expect((await calls(page)).filter(call => call.method.startsWith("assistant") && call.method !== "assistantHistory"))
    .toEqual([
      { method: "assistantConsent", args: ["openai|api.openai.com"] },
      { method: "assistantAsk", args: ["synthetic", "When is the launch?"] },
    ]);
  await expect(field).toHaveValue("");

  const log = page.getByRole("log", { name: "Meeting assistant" });
  await expect(log.getByText("When is the launch?")).toBeVisible();
  await expect(log.getByText("Thinking…")).toBeVisible();
  await expect(page.getByRole("button", { name: "Stop answer" })).toBeVisible();

  // An unclosed marker stays hidden while the text streams in.
  await page.evaluate(() => (window as unknown as { assistantStream: (text: string) => void }).assistantStream("The launch is **Fri"));
  await expect(log).toContainText("The launch is Fri");
  await expect(log).not.toContainText("**");
  await page.evaluate(() => (window as unknown as { assistantStream: (text: string) => void })
    .assistantStream("The launch is **Friday** [12:40, Ana]"));
  await expect(log.locator("strong")).toHaveText("Friday");
  await expect(log.locator(".meeting-citation")).toHaveText("[12:40, Ana]");

  await page.evaluate(() => (window as unknown as { assistantFinish: () => void }).assistantFinish());
  // The tools sit under the answer and show only while the pointer is on it.
  const tools = log.locator(".meeting-assistant-actions");
  await page.mouse.move(0, 0);
  await expect(tools).toHaveCSS("opacity", "0");
  await log.getByText("The launch is").hover();
  await expect(tools).toHaveCSS("opacity", "1");
  await expect(log.getByText(/Done in/)).toHaveCount(0);
  await expect(log.getByText("When is the launch?")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Send question" })).toBeVisible();

  await log.getByRole("button", { name: "Add to notes" }).click();
  await expect.poll(async () => (await calls(page)).find(call => call.method === "save")?.args[1])
    .toEqual({ notes: "Agenda\n\nThe launch is **Friday** [12:40, Ana]" });
  await expect(log).toBeHidden();
  const question = page.getByRole("button", { name: "Show conversation" });
  await expect(question).toContainText("When is the launch?");
  await question.click();
  await log.getByRole("button", { name: "Copy answer" }).click();
  await expect.poll(async () => (await calls(page)).find(call => call.method === "copy")?.args)
    .toEqual(["The launch is **Friday** [12:40, Ana]"]);

  await field.focus();
  await page.keyboard.press("Escape");
  await expect(log).toBeHidden();
  await expect(field).toBeFocused();
  await page.getByRole("button", { name: "Show conversation" }).click();
  await expect(log).toBeVisible();

  for (const width of [440, 640, 1040]) {
    await page.setViewportSize({ width, height: 760 });
    const composer = await page.locator(".meeting-assistant-composer").boundingBox();
    expect(composer!.x).toBeGreaterThanOrEqual(0);
    expect(composer!.x + composer!.width).toBeLessThanOrEqual(width);
    const card = await page.locator(".meeting-assistant-card").boundingBox();
    expect(card!.height).toBeLessThanOrEqual(760 * 0.6 + 1);
  }
});

test("without a route the composer points to model settings", async ({ page }) => {
  await open(page, null);
  await expect(page.getByText("Choose a text model for the meeting assistant.")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Ask about this meeting" })).toHaveCount(0);
  await page.getByRole("button", { name: "Model settings" }).click();
  await expect.poll(async () => (await calls(page)).some(call => call.method === "window" && call.args[0] === "meetingModels"))
    .toBe(true);
});

test("a local route asks without a consent dialog", async ({ page }) => {
  await open(page, { provider: "openai", model: "llama", label: "Local", local: true, key: "local|127.0.0.1", consented: true });
  const field = page.getByRole("textbox", { name: "Ask about this meeting" });
  await field.fill("Summarize so far");
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect.poll(async () => (await calls(page)).some(call => call.method === "assistantAsk")).toBe(true);
});

test("a quick prompt asks a saved prompt and hides while the user types", async ({ page }) => {
  await open(page, { provider: "openai", model: "llama", label: "Local", local: true, key: "local|127.0.0.1", consented: true });
  const prompts = page.getByRole("group", { name: "Saved prompts" });
  await expect(prompts.getByRole("button")).toHaveText(["Summarize so far", "What should I say next?"]);
  const field = page.getByRole("textbox", { name: "Ask about this meeting" });
  await field.fill("Who");
  await expect(prompts).toHaveCount(0);
  await field.fill("");
  await prompts.getByRole("button", { name: "What should I say next?" }).click();
  await expect.poll(async () => (await calls(page)).find(call => call.method === "assistantPrompt")?.args).toEqual(["synthetic", "next"]);
  const log = page.getByRole("log", { name: "Meeting assistant" });
  await expect(log.getByText("What should I say next?")).toBeVisible();
  // While the answer streams, the quick prompts stay away.
  await expect(page.getByRole("group", { name: "Saved prompts" })).toHaveCount(0);
});

test("a long meeting shows how far the earlier parts are summarized", async ({ page }) => {
  await open(page, { provider: "openai", model: "llama", label: "Local", local: true, key: "local|127.0.0.1", consented: true });
  const field = page.getByRole("textbox", { name: "Ask about this meeting" });
  await field.fill("What happened?");
  await field.press("Enter");
  const log = page.getByRole("log", { name: "Meeting assistant" });
  await expect(log.getByText("Thinking…")).toBeVisible();
  await page.evaluate(() => (window as unknown as { assistantPhase: (done: number, total: number) => void }).assistantPhase(2, 9));
  await expect(log.getByRole("status")).toHaveText("Reading earlier parts of the meeting (2 of 9)…");
});

test("a citation opens the transcript at the cited line", async ({ page }) => {
  const segments = Array.from({ length: 40 }, (_, index) => ({ start: index * 10, end: index * 10 + 9, text: `Line ${index}.`, speaker: 1 }));
  await open(page, { provider: "openai", model: "llama", label: "Local", local: true, key: "local|127.0.0.1", consented: true },
    { segments, speakers: { 1: "Ana" } });
  const field = page.getByRole("textbox", { name: "Ask about this meeting" });
  await field.fill("When did Ana agree?");
  await field.press("Enter");
  await page.evaluate(() => (window as unknown as { assistantStream: (text: string) => void }).assistantStream("Ana agreed at [03:20, Ana]."));
  await page.evaluate(() => (window as unknown as { assistantFinish: () => void }).assistantFinish());
  const log = page.getByRole("log", { name: "Meeting assistant" });
  await log.getByRole("button", { name: "Show in transcript: 03:20, Ana" }).click();
  await expect(log).toBeHidden();
  await expect(page.getByRole("tab", { name: "Transcript" })).toHaveAttribute("aria-selected", "true");
  const line = page.locator('li[data-start="200"]');
  await expect(line).toHaveAttribute("data-cited", "true");
  await expect(line).toBeInViewport();
  await expect(line).not.toHaveAttribute("data-cited", "true", { timeout: 4000 });
});
