import type { Page, Request } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { test, expect, settingsScenario } from "./settings-fixture";
import { navigate, openSettings, closeSettings, openReviewSettings, openTranscriptionSettings, settingsDialog, openDisclosure, settingsSectionLabel, workspaceGroupFor, workspaceTitle } from "./settings-navigation";
import type { Meeting, MeetingState } from "../src/meetings/bridge";

settingsScenario({ locale: "en" }, () => {
  test("one setup action tracks the models before enabling a new meeting", async ({ page }, testInfo) => {
    await page.evaluate(() => {
      const desktop = window.clarifyDesktop!;
      desktop.separateMeetingWindow = true;
      const rpc = desktop.call.bind(desktop);
      const state: MeetingState = {
        supported: true, setupReady: false, installStage: null, installProgress: 0,
        active: null, partial: "", generating: null, summaryAvailable: false,
        summaryPending: null, summaryError: null, summaryRevision: 0, libraryRevision: 0,
        error: "", loopback: true,
      };
      const publish = (patch: Partial<MeetingState>) => {
        Object.assign(state, patch);
        (window as any).__testDesktop.state({ event: "meetings", state: { ...state } });
      };
      (window as any).__meetingSetup = publish;
      desktop.call = async (channel, method, args) => {
        if (channel !== "meetings") return rpc(channel, method, args);
        if (method === "list") return [] as any;
        if (method === "state") return { ...state } as any;
        if (method === "install") {
          publish({ installStage: "speech", installProgress: 25 });
          return undefined as any;
        }
        throw new Error(`Unexpected meeting method: ${method}`);
      };
    });
    await navigate(page, "Meetings");
    const setup = page.getByRole("region", { name: "Set up meetings" });
    const create = page.getByRole("button", { name: "New meeting" });
    await expect(create).toBeHidden();
    const download = setup.getByRole("button", { name: "Download models" });
    await download.focus();
    await page.keyboard.press("Enter");
    await expect(setup.getByRole("progressbar", { name: "Downloading the transcription model…" })).toHaveAttribute("value", "25");

    await page.evaluate(() => (window as any).__meetingSetup({ installStage: "speakers", installProgress: 45 }));
    await expect(setup.getByRole("progressbar", { name: "Downloading the speaker model…" })).toHaveAttribute("value", "45");
    await page.setViewportSize({ width: 640, height: 640 });
    await expect(page.evaluate(() => document.documentElement.scrollWidth)).resolves.toBe(640);
    await page.screenshot({ path: testInfo.outputPath("meetings-setup-compact.png") });

    await page.evaluate(() => (window as any).__meetingSetup({ installStage: "overlap", installProgress: 70 }));
    await expect(setup.getByRole("progressbar", { name: "Preparing models for overlapping speech…" })).toBeVisible();
    await expect(create).toBeHidden();
    await page.evaluate(() => (window as any).__meetingSetup({ installStage: null, setupReady: true, overlapInstalled: true }));
    await expect(setup).toBeHidden();
    await expect(create).toBeEnabled();
    await expect(create).toBeFocused();
  });

  test("saved meeting prompts save at once, record a shortcut and refuse a taken one", async ({ page }, testInfo) => {
    await page.evaluate(() => {
      const desktop = window.clarifyDesktop!;
      desktop.separateMeetingWindow = true;
      const rpc = desktop.call.bind(desktop);
      const state: MeetingState = {
        supported: true, setupReady: true, installStage: null, installProgress: 0,
        active: null, partial: "", generating: null, summaryAvailable: false,
        summaryPending: null, summaryError: null, summaryRevision: 0, libraryRevision: 0,
        error: "", loopback: true,
        assistant: { route: null, job: null, revision: 0, prompts: [
          { id: "summary", label: "Summarize so far" }, { id: "actions", label: "Action items" },
          { id: "missed", label: "What did I miss?" }, { id: "next", label: "What should I say next?" },
        ] },
      };
      desktop.call = async (channel, method, args) => {
        if (channel !== "meetings") return rpc(channel, method, args);
        if (method === "list") return [] as any;
        if (method === "state") return { ...state } as any;
        throw new Error(`Unexpected meeting method: ${method}`);
      };
    });
    await navigate(page, "Meetings");
    await openDisclosure(page, "Meeting prompts and AI apps");
    const section = page.getByRole("region", { name: "Saved prompts" });
    for (const name of ["Summarize so far", "Action items", "What did I miss?", "What should I say next?"]) {
      await expect(section.getByText(name, { exact: true })).toBeVisible();
    }
    await section.getByRole("button", { name: "Edit prompt: What should I say next?" }).click();
    const dialog = page.getByRole("dialog", { name: "Edit prompt" });
    await expect(dialog.getByRole("textbox", { name: "Name" })).toHaveAttribute("placeholder", "What should I say next?");
    const screen = dialog.getByRole("switch", { name: "Include a screenshot" });
    await expect(screen).toBeDisabled();
    await dialog.getByRole("button", { name: "Set shortcut" }).click();
    const capture = dialog.getByRole("textbox", { name: "Shortcut" });
    await expect(capture).toBeFocused();
    await page.keyboard.press("Control+Shift+N");
    await expect(dialog.getByRole("button", { name: "Remove shortcut" })).toBeVisible();
    await expect(screen).not.toBeChecked();
    await screen.press("Space");
    await expect(screen).toBeChecked();
    await dialog.getByRole("button", { name: "Save" }).click();
    await expect(dialog).toBeHidden();
    await expect(section.getByRole("button", { name: /Shortcut: Ctrl\+Shift\+N/ })).toBeVisible();

    await section.getByRole("button", { name: /Shortcut: Ctrl\+Shift\+N/ }).click();
    await expect(screen).toBeChecked();
    await page.emulateMedia({ reducedMotion: "reduce" });
    for (const width of [640, 820, 1040]) {
      await page.setViewportSize({ width, height: 640 });
      await expect(dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).resolves.toBeTruthy();
      await expect(dialog.getByRole("button", { name: "Save" })).toBeInViewport();
      await expect(screen).toBeInViewport();
      await page.screenshot({ path: testInfo.outputPath(`meeting-screen-${width}.png`) });
    }
    await dialog.getByRole("button", { name: "Remove shortcut" }).click();
    await expect(screen).not.toBeChecked();
    await expect(screen).toBeDisabled();
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();

    // Alt+L starts dictation, so a prompt cannot take it.
    await section.getByRole("button", { name: "Add prompt" }).click();
    const create = page.getByRole("dialog", { name: "New prompt" });
    await create.getByRole("textbox", { name: "Name" }).fill("Risks");
    await page.setViewportSize({ width: 640, height: 540 });
    const longPrompt = "List the risks and who owns each one. ".repeat(300).trim();
    await create.getByRole("textbox", { name: "Prompt" }).fill(longPrompt);
    await create.getByRole("button", { name: "Set shortcut" }).click();
    await expect(create.getByRole("textbox", { name: "Shortcut" })).toBeFocused();
    const cancelCapture = create.getByRole("button", { name: "Cancel capture" });
    const screenLabel = create.getByText("Include a screenshot", { exact: true });
    const buttonBounds = await cancelCapture.boundingBox();
    expect((await screenLabel.boundingBox())!.y).toBeGreaterThan(buttonBounds!.y + buttonBounds!.height);
    // Press the keys one by one: a combined Alt+L types "¬" on a macOS test host.
    await page.keyboard.down("Alt");
    await page.keyboard.press("KeyL");
    await page.keyboard.up("Alt");
    await create.getByRole("button", { name: "Save" }).click();
    await expect(create.getByRole("alert")).toHaveText("Another Clarify shortcut uses this key combination. Choose a different one.");
    await create.getByRole("button", { name: "Remove shortcut" }).click();
    await create.getByRole("button", { name: "Save" }).click();
    await expect(create).toBeHidden();
    await expect(section.getByText("Risks", { exact: true })).toBeVisible();
    // The list shows the start of a long prompt; the editor keeps all of it.
    const excerpt = section.getByText(/^List the risks/);
    await expect(excerpt).toHaveText(/…$/);
    expect((await excerpt.textContent())!.length).toBeLessThanOrEqual(201);

    await section.getByRole("button", { name: "Edit prompt: Risks" }).click();
    await expect(dialog.getByRole("textbox", { name: "Prompt" })).toHaveValue(longPrompt);
    await dialog.getByRole("button", { name: "Delete prompt" }).click();
    await expect(section.getByText("Risks", { exact: true })).toHaveCount(0);
    await expect(section.getByText("What should I say next?", { exact: true })).toBeVisible();
  });

  test("Meetings MCP setup copies connection details and returns keyboard focus", async ({ page }, testInfo) => {
    await page.evaluate(() => {
      const desktop = window.clarifyDesktop!;
      const rpc = desktop.call.bind(desktop);
      const state: MeetingState = {
        supported: true, setupReady: true, installStage: null, installProgress: 0,
        active: null, partial: "", generating: null, summaryAvailable: false,
        summaryPending: null, summaryError: null, summaryRevision: 0, libraryRevision: 0,
        error: "", loopback: true,
      };
      let failCopy = true;
      (window as any).__mcpCopied = [];
      desktop.call = async (channel, method, args) => {
        if (channel !== "meetings") return rpc(channel, method, args);
        if (method === "state") return state as any;
        if (method === "list") return [] as any;
        if (method === "copyMcpSetup") {
          if (failCopy) {
            failCopy = false;
            throw new Error("clipboard unavailable");
          }
          (window as any).__mcpCopied.push(args[0]);
          return undefined as any;
        }
        throw new Error(`Unexpected meeting method: ${method}`);
      };
    });
    await navigate(page, "Meetings");
    await openDisclosure(page, "Meeting prompts and AI apps");
    const trigger = page.getByRole("button", { name: "Set up MCP" });
    await trigger.focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", { name: "Use meetings in an AI app" });
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText("this profile");
    for (const width of [640, 820, 1040]) {
      await page.setViewportSize({ width, height: 640 });
      await expect(page.evaluate(() => document.documentElement.scrollWidth)).resolves.toBe(width);
      const bounds = await dialog.boundingBox();
      expect(bounds).not.toBeNull();
      expect(bounds!.x).toBeGreaterThanOrEqual(0);
      expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width);
      expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(640);
      await page.screenshot({ animations: "disabled", path: testInfo.outputPath(`meeting-mcp-${width}.png`) });
    }
    const codex = dialog.getByRole("button", { name: "Copy Codex command" });
    await codex.click();
    await expect(dialog.getByRole("alert")).toHaveText("Could not copy. Try again.");
    await codex.click();
    await expect(dialog.getByRole("status")).toHaveText("Copied to clipboard");
    await dialog.getByRole("button", { name: "Copy configuration" }).click();
    await expect.poll(() => page.evaluate(() => (window as any).__mcpCopied)).toEqual([
      "codexCommand", "config",
    ]);
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(trigger).toBeFocused();
  });

  test("meeting shortcut reopens the exact note from Home and summary requires an explicit stop choice", async ({ page }, testInfo) => {
    await page.evaluate(() => {
      const testWindow = window as any;
      const desktop = window.clarifyDesktop!;
      const call = desktop.call.bind(desktop);
      const stamp = Date.now();
      const note: Meeting = {
        id: "active-note", title: "Synthetic planning meeting", notes: "Keep this note.",
        createdAt: stamp, updatedAt: stamp, startedAt: stamp, duration: 18, status: "paused",
        source: "mic", error: "", hasSummary: false, summary: "",
        segments: [{ start: 0, end: 4, text: "The group approved the plan." }],
      };
      const other = { ...note, id: "other-note", title: "Other meeting", status: "completed" };
      let state: MeetingState = {
        supported: true, setupReady: true, installStage: null, installProgress: 0,
        active: null, partial: "", generating: null, summaryAvailable: false,
        summaryPending: null, summaryError: null, summaryRevision: 0, libraryRevision: 0, error: "", loopback: false,
      };
      testWindow.__meetingRequests = [];
      testWindow.__meetingState = (patch: Partial<MeetingState>) => {
        state = { ...state, ...patch };
        testWindow.__testDesktop.state({ event: "meetings", state });
      };
      testWindow.__meetingStatus = (status: Meeting["status"]) => {
        note.status = status;
        testWindow.__meetingState({ active: status === "completed" ? null : { ...note } });
      };
      testWindow.__finishSummary = () => {
        note.summary = "## Decisions\n\nThe group approved the plan.";
        note.hasSummary = true;
        testWindow.__meetingState({ generating: null, summaryRevision: 1 });
      };
      desktop.call = async (channel, method, args) => {
        if (channel !== "meetings") return call(channel, method, args);
        testWindow.__meetingRequests.push([method, ...args]);
        if (method === "state") return state as any;
        if (method === "list") return [note, other] as any;
        if (method === "get") return (args[0] === note.id ? note : other) as any;
        if (method === "stopAndGenerate") {
          testWindow.__meetingState({ summaryPending: note.id });
          testWindow.__meetingStatus("finalizing");
          return undefined as any;
        }
        throw new Error(`Unexpected meeting method: ${method}`);
      };
    });
    await navigate(page, "Meetings");
    await page.getByRole("button", { name: /Other meeting/ }).click();
    const title = page.getByRole("textbox", { name: "Meeting title" });
    await expect(title).toHaveValue("Other meeting");
    await navigate(page, "Home");
    await page.evaluate(() => (window as any).__testDesktop.window("meetings", "active-note"));
    await expect(title).toHaveValue("Synthetic planning meeting");
    await page.evaluate(() => (window as any).__meetingStatus("paused"));
    await expect(page.getByRole("button", { name: "Resume", exact: true })).toBeVisible();
    await expect(page.getByRole("textbox", { name: "My notes", exact: true })).toHaveValue("Keep this note.");
    await page.screenshot({ path: testInfo.outputPath("paused.png") });
    await page.evaluate(() => (window as any).__meetingStatus("recording"));
    await expect(page.getByRole("button", { name: "End meeting" })).toBeEnabled();
    const notes = page.getByRole("tab", { name: "My notes" });
    await notes.focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: "Transcript" })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.getByText("The group approved the plan.", { exact: true })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath("recording.png") });
    await page.getByRole("tab", { name: "Generated notes" }).click();
    const stopAndGenerate = page.getByRole("button", { name: "End and create notes", exact: true });
    await expect(stopAndGenerate).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Model settings" })).toBeVisible();
    await page.evaluate(() => (window as any).__meetingState({ summaryAvailable: true }));
    for (const width of [640, 820, 1040]) {
      await page.setViewportSize({ width, height: 700 });
      await expect(stopAndGenerate).toBeVisible();
      await expect(page.evaluate(() => document.documentElement.scrollWidth)).resolves.toBe(width);
      await page.screenshot({ path: testInfo.outputPath(`stop-choice-${width}.png`) });
    }
    const stopRequests = () => page.evaluate(() => (window as any).__meetingRequests.filter(
      ([method]: string[]) => ["stop", "stopAndGenerate", "summarize"].includes(method),
    ));
    expect(await stopRequests()).toEqual([]);
    await page.getByRole("combobox", { name: "Template" }).click();
    await page.getByRole("option", { name: "Decisions" }).click();
    await stopAndGenerate.click();
    expect(await stopRequests()).toEqual([["stopAndGenerate", "active-note", "decisions"]]);
    await expect(page.getByText("Saving the transcript before generating notes…")).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath("finalizing.png") });
    await page.evaluate(() => {
      (window as any).__meetingStatus("completed");
      (window as any).__meetingState({ summaryPending: null, generating: "active-note" });
    });
    await expect(page.getByRole("status").filter({ hasText: "Generating notes…" })).toBeVisible();
    await page.evaluate(() => (window as any).__finishSummary());
    await expect(page.getByRole("heading", { name: "Decisions" })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath("generated.png") });
  });

  test("a missing Input Monitoring permission shows a translated error with its fix", async ({ page }, testInfo) => {
    await page.evaluate(() => {
      const testWindow = window as any;
      const settings = testWindow.__testSettings;
      const call = window.clarifyDesktop!.call.bind(window.clarifyDesktop!);
      testWindow.__inputMonitoring = { status: "request", requests: [] as string[] };
      const withStatus = (value: any) => value && typeof value === "object" && !Array.isArray(value)
        ? { ...value, inputMonitoringStatus: testWindow.__inputMonitoring.status } : value;
      testWindow.__testSettings = async (request: { method: string; args: unknown[] }) => {
        if (request.method !== "inputMonitoringCommand") return withStatus(await settings(request));
        testWindow.__inputMonitoring.requests.push(request.args[0]);
        // macOS shows no prompt after an earlier denial; only System Settings can allow access.
        if (request.args[0] === "request") testWindow.__inputMonitoring.status = "settings";
        if (request.args[0] === "open" && testWindow.__inputMonitoring.grantOnOpen) testWindow.__inputMonitoring.status = "allowed";
        return withStatus(await settings({ method: "snapshot", args: [] }));
      };
      window.clarifyDesktop!.call = async (channel, method, args) => {
        if (channel === "settings" && (method === "savePreference" || method === "saveTextAction") && testWindow.__inputMonitoring.status !== "allowed") {
          // Electron adds this prefix to every rejected IPC call.
          throw new Error("Error invoking remote method 'clarify:call': Error: O macOS precisa da sua autorização para atalhos com Fn ou só modificadores.");
        }
        return call(channel, method, args);
      };
    });
    await navigate(page, "Style");
    await page.getByRole("combobox", { name: "Output language", exact: true }).click();
    await page.getByRole("option", { name: "Español", exact: true }).click();
    const alert = page.getByRole("alert");
    const message = "macOS needs your permission for shortcuts that use Fn or only modifier keys.";
    await expect(alert).toContainText(message);
    await alert.getByRole("button", { name: "Allow global shortcuts" }).click();
    // The notice stays until access is allowed, and the next step opens System Settings.
    const open = alert.getByRole("button", { name: "Open Input Monitoring" });
    await expect(open).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath("input-monitoring-error.png") });
    await page.setViewportSize({ width: 640, height: 760 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath("input-monitoring-error-compact.png") });
    await open.click();
    await expect(open).toBeEnabled();
    expect(await page.evaluate(() => (window as any).__inputMonitoring.requests)).toEqual(["request", "open"]);
    await page.evaluate(() => { (window as any).__inputMonitoring.status = "allowed"; });
    await expect(alert).toHaveCount(0);
    // The failed change was not saved. The confirmation tells the user to make it again.
    const allowed = page.locator(".settings-notice");
    await expect(allowed).toHaveText("macOS allowed access. Make the change again.");
    await page.screenshot({ path: testInfo.outputPath("input-monitoring-allowed-compact.png") });
    await page.setViewportSize({ width: 1040, height: 760 });
    await page.screenshot({ path: testInfo.outputPath("input-monitoring-allowed.png") });
    await page.getByRole("combobox", { name: "Output language", exact: true }).click();
    await page.getByRole("option", { name: "Español", exact: true }).click();
    await expect(allowed).toHaveCount(0);
    await expect(page.getByRole("combobox", { name: "Output language", exact: true })).toContainText("Español");

    await page.evaluate(() => { (window as any).__inputMonitoring.status = "settings"; });
    await navigate(page, "Actions");
    await page.getByRole("button", { name: "New action", exact: true }).click();
    const editor = page.getByRole("dialog", { name: "New action", exact: true });
    await editor.getByRole("textbox", { name: "Action name", exact: true }).fill("Summary");
    await editor.getByRole("textbox", { name: "Action instructions", exact: true }).fill("Summarize the text.");
    await editor.getByRole("button", { name: "Save action", exact: true }).click();
    await expect(editor.getByRole("alert")).toContainText(message);
    await page.screenshot({ path: testInfo.outputPath("input-monitoring-editor.png") });
    // Access can be allowed before the click finishes. The confirmation must still appear.
    await page.evaluate(() => { (window as any).__inputMonitoring.grantOnOpen = true; });
    await editor.getByRole("button", { name: "Open Input Monitoring" }).click();
    await expect(editor.locator(".settings-notice")).toHaveText("macOS allowed access. Make the change again.");
    await page.screenshot({ path: testInfo.outputPath("input-monitoring-editor-allowed.png") });
    // A newer local error replaces the confirmation.
    const name = editor.getByRole("textbox", { name: "Action name", exact: true });
    await name.fill("");
    await editor.getByRole("button", { name: "Save action", exact: true }).click();
    await expect(editor.getByRole("alert")).toBeVisible();
    await expect(editor.locator(".settings-notice")).toHaveCount(0);
    await name.fill("Summary");
    await editor.getByRole("button", { name: "Save action", exact: true }).click();
    await expect(editor.getByRole("alert")).toHaveCount(0);
  });
});

test("usage metrics require explicit consent independently of history", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 640, height: 480 });
  await navigate(page, "Privacidade");
  const consent = page.getByRole("switch", { name: "Compartilhar dados de uso", exact: true });
  const history = page.getByRole("switch", { name: "Salvar histórico", exact: true });
  const original = await history.isChecked();
  await expect(consent).toHaveAttribute("aria-checked", "false");
  await consent.scrollIntoViewIfNeeded();
  await expect(consent).toHaveAccessibleDescription(/O Railway registra seu IP por até 90 dias/);
  await page.screenshot({ path: testInfo.outputPath("metrics-compact.png") });
  for (const enabled of [true, false]) {
    const saved = page.waitForResponse(response => response.url().endsWith("/__test_rpc") &&
      response.request().postDataJSON().method === "savePreference");
    await consent.press("Space");
    await saved;
    const state = await page.evaluate(() => (window as any).__testSettings({ method: "load", args: [] }));
    expect(state.usageMetricsEnabled).toBe(enabled);
    expect(state.historyEnabled).toBe(original);
    await expect(consent).toHaveAttribute("aria-checked", String(enabled));
  }
});

test("diagnostics are generated on request, reviewed and saved locally", async ({ page }, testInfo) => {
  let requests = 0;
  await page.route("**/__test_rpc", async route => {
    if (route.request().postDataJSON().method !== "getDiagnostics") return route.fallback();
    requests++;
    if (requests === 1) return route.fulfill({ json: { error: "Could not generate report" } });
    return route.fallback();
  });
  await navigate(page, "Privacidade");
  expect(requests).toBe(0);
  const generate = page.getByRole("button", { name: "Gerar diagnóstico", exact: true });
  await generate.click();
  await expect(page.getByRole("alert")).toHaveText("Não foi possível gerar o diagnóstico. Tente novamente.");
  await generate.click();
  const report = page.getByRole("textbox", { name: "Conteúdo do diagnóstico", exact: true });
  await expect(report).toHaveValue(/"application"/);
  await expect(report).toHaveAttribute("readonly", "");
  const contents = await report.inputValue();
  expect(JSON.parse(contents).application.name).toBe("Clarify");
  expect(requests).toBe(2);
  const saving = page.waitForEvent("download");
  const save = page.getByRole("button", { name: "Salvar diagnóstico", exact: true });
  await save.click();
  const download = await saving;
  expect(download.suggestedFilename()).toBe("clarify-diagnostics.json");
  expect(await readFile((await download.path())!, "utf8")).toBe(contents);
  await page.screenshot({ path: testInfo.outputPath("diagnostics.png") });
  await page.setViewportSize({ width: 640, height: 520 });
  await save.scrollIntoViewIfNeeded();
  await expect(save).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(640);
  await page.screenshot({ path: testInfo.outputPath("diagnostics-compact.png") });
});

for (const method of ["testMicrophone", "stopMicrophoneTest", "refreshMicrophones"] as const) {
  test(`responsive operations: ${method} keeps navigation and unrelated controls stable`, async ({ page }) => {
    await navigate(page, "Ditado");
    if (method === "stopMicrophoneTest") {
      await page.getByRole("button", { name: "Testar microfone", exact: true }).click();
      await expect(page.getByRole("button", { name: "Parar teste", exact: true })).toBeVisible();
    }
    let release!: () => void;
    let started!: () => void;
    const held = new Promise<void>(resolve => { release = resolve; });
    const entered = new Promise<void>(resolve => { started = resolve; });
    await page.route("**/__test_rpc", async route => {
      if (route.request().postDataJSON().method === method) { started(); await held; }
      await route.fallback();
    });
    const navigation = settingsDialog(page).getByRole("button", { name: "Ditado", exact: true });
    const before = await navigation.evaluate(element => getComputedStyle(element).opacity);
    try {
      if (method === "refreshMicrophones") {
        await page.getByRole("combobox", { name: "Microfone", exact: true }).click();
        await page.getByRole("button", { name: "Atualizar microfone", exact: true }).click();
      } else {
        await page.getByRole("button", { name: method === "testMicrophone" ? "Testar microfone" : "Parar teste", exact: true }).click();
      }
      await entered;
      if (method === "refreshMicrophones" && await page.getByRole("combobox", { name: "Microfone", exact: true }).getAttribute("aria-expanded") === "true") await page.keyboard.press("Escape");
      await expect(navigation).toBeEnabled();
      await expect(navigation).toHaveCSS("opacity", before);
      await expect(page.getByRole("button", { name: "Limites e parada automática", exact: true })).toBeEnabled();
      await navigation.click();
      await expect(settingsDialog(page).getByRole("heading", { name: "Ditado", exact: true })).toBeVisible();
      await expect(page.getByRole("combobox", { name: "Microfone", exact: true })).toBeEnabled();
    } finally { release(); }
  });
}

test("responsive operations: saving text allows navigation and preserves edits typed during the save", async ({ page }) => {
  await openReviewSettings(page);
  const prompt = page.getByRole("textbox", { name: "Instruções", exact: true });
  await prompt.fill("First text revision.");
  let release!: () => void;
  let started!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  const entered = new Promise<void>(resolve => { started = resolve; });
  await page.route("**/__test_rpc", async route => {
    if (route.request().postDataJSON().method === "save") { started(); await held; }
    await route.fallback();
  });
  try {
    await page.getByRole("button", { name: "Salvar alterações", exact: true }).click();
    await entered;
    await expect(prompt).toBeEnabled();
    await prompt.fill("Newer unsaved revision.");
    await navigate(page, "Privacidade");
    await expect(page.getByRole("switch", { name: "Salvar histórico", exact: true })).toBeVisible();
  } finally { release(); }
  await openReviewSettings(page);
  await expect(prompt).toHaveValue("Newer unsaved revision.");
  await expect(page.getByRole("button", { name: "Salvar alterações", exact: true })).toBeVisible();
});

test("dictation model tabs wait for the correct route and save both instruction drafts", async ({ page }) => {
  await openReviewSettings(page);
  await page.getByRole("textbox", { name: "Instruções", exact: true }).fill("Review draft");
  let release!: () => void, started!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  const entered = new Promise<void>(resolve => { started = resolve; });
  await page.route("**/__test_rpc", async route => {
    const request = route.request().postDataJSON();
    if (request.method === "selectWorkflow" && request.args[0] === "transcription") { started(); await held; }
    await route.fallback();
  });
  try {
    await openTranscriptionSettings(page);
    await entered;
    await expect(page.getByRole("combobox", { name: "Serviço", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Salvar alterações", exact: true })).toBeDisabled();
    await expect(settingsDialog(page).getByRole("button", { name: "Ditado", exact: true })).toBeEnabled();
  } finally { release(); }
  await openDisclosure(page, "Instruções da transcrição");
  await page.getByRole("textbox", { name: "Instruções da transcrição", exact: true }).fill("Transcription draft");
  await page.getByRole("button", { name: "Salvar alterações", exact: true }).click();
  await expect(page.getByRole("button", { name: "Salvar alterações", exact: true })).toBeHidden();
  await page.reload();
  await openReviewSettings(page);
  await expect(page.getByRole("textbox", { name: "Instruções", exact: true })).toHaveValue("Review draft");
  await openTranscriptionSettings(page);
  await openDisclosure(page, "Instruções da transcrição");
  await expect(page.getByRole("textbox", { name: "Instruções da transcrição", exact: true })).toHaveValue("Transcription draft");
});

test("automatic preferences: switches persist without committing a pending prompt", async ({ page }) => {
  await openReviewSettings(page);
  const prompt = page.getByRole("textbox", { name: "Instruções", exact: true });
  const original = await prompt.inputValue();
  const originalScope = await page.evaluate(async () => (window as any).__testSettings({ method: "snapshot", args: [] }).then((state: any) => state.selectedScope));
  await prompt.fill("Text draft must stay private until Save.");
  await navigate(page, "Privacidade");
  const setting = page.getByRole("switch", { name: "Salvar histórico", exact: true });
  const checked = await setting.isChecked();
  const response = page.waitForResponse(response => response.url().endsWith("/__test_rpc") && response.request().postDataJSON().method === "savePreference");
  await setting.click();
  await response;
  const persisted = await page.evaluate(async scope => {
    const invoke = (method: string, args: unknown[]) => (window as any).__testSettings({ method, args });
    await invoke("selectWorkflow", [scope]);
    return invoke("load", []);
  }, originalScope);
  expect(persisted.historyEnabled).toBe(!checked);
  expect(persisted.routePrompt).toBe(original);
  await openReviewSettings(page);
  await expect(prompt).toHaveValue("Text draft must stay private until Save.");
  await page.keyboard.press("Control+k");
  await expect(page.getByRole("dialog")).toHaveCount(1);
  await prompt.focus();
  await prompt.evaluate((field: HTMLTextAreaElement) => field.setSelectionRange(field.value.length, field.value.length));
  await prompt.press("/");
  await expect(prompt).toHaveValue("Text draft must stay private until Save./");
});

test("desktop navigation: Settings sections retain keyboard navigation at every width", async ({ page }, testInfo) => {
  for (const width of [1040, 820, 640]) {
    await page.setViewportSize({ width, height: 740 });
    const dialog = await openSettings(page, "Geral");
    const navigation = dialog.getByRole("navigation");
    if (width < 768) {
      const picker = navigation.getByRole("combobox");
      await picker.focus();
      await page.keyboard.press("Enter");
      await page.getByRole("option", { name: "Modelos e serviços" }).click();
    } else {
      await expect(navigation.getByRole("button")).toHaveText([
        "Ditado", "Atalhos", "Modelos e serviços", "Dispositivos", "Dados e privacidade", "Aplicativo", "Conta",
      ]);
      await navigation.getByRole("button", { name: "Ditado", exact: true }).focus();
      await page.keyboard.press("Tab");
      await expect(navigation.getByRole("button", { name: "Atalhos", exact: true })).toBeFocused();
      await page.keyboard.press("Tab");
      await expect(navigation.getByRole("button", { name: "Modelos e serviços", exact: true })).toBeFocused();
      await page.keyboard.press("Enter");
      await expect(navigation.getByRole("button", { name: "Conta", exact: true })).toBeInViewport();
    }
    await expect(dialog.getByRole("heading", { level: 2, name: "Modelos e serviços", exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    await page.screenshot({ path: testInfo.outputPath(`navigation-${width}.png`) });
    await closeSettings(page);
  }
});

test("settings search opens the matching controls and keeps pending drafts", async ({ page }) => {
  const dialog = await openSettings(page, "Ditado");
  const search = dialog.getByRole("searchbox", { name: "Buscar configurações" });
  await search.fill("chave de api");
  await search.press("Enter");
  await expect(dialog.locator("#cloud-services")).toBeVisible();
  const key = dialog.getByLabel("Chave de API", { exact: true });
  await key.fill("fixture-only");
  await search.fill("diagnostico");
  await search.press("Escape");
  await expect(search).toHaveValue("");
  await expect(key).toHaveValue("fixture-only");
  await page.setViewportSize({ width: 640, height: 740 });
  await search.fill("diagnostico");
  await search.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(dialog.getByRole("button", { name: "Gerar diagnóstico" })).toBeFocused();
  await search.fill("chave de api");
  await search.press("Enter");
  await expect(key).toHaveValue("fixture-only");
});

test("desktop navigation: global search shortcuts are not intercepted", async ({ page }) => {
  await closeSettings(page);
  await page.evaluate(() => {
    (window as any).__shortcutEvents = [];
    window.addEventListener("keydown", event => {
      if (event.key === "/" || event.key.toLowerCase() === "f") {
        (window as any).__shortcutEvents.push({ key: event.key, prevented: event.defaultPrevented });
      }
    });
  });
  await page.getByRole("navigation").getByRole("button", { name: "Início", exact: true }).focus();
  await page.keyboard.press("/");
  await page.keyboard.press("Control+f");
  expect(await page.evaluate(() => (window as any).__shortcutEvents)).toEqual([
    { key: "/", prevented: false }, { key: "f", prevented: false },
  ]);
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("settings organization: tasks and action editors replace workflow destinations", async ({ page }) => {
  await closeSettings(page);
  const navigation = page.locator("aside nav");
  expect(await navigation.getByRole("button").evaluateAll(buttons => buttons.map(button => button.getAttribute("aria-label")))).toEqual([
    "Início", "Biblioteca", "Escrita", "Reuniões", "Configurações",
  ]);
  await openSettings(page, "Ditado");
  await expect(page.getByRole("button", { name: "Limites e parada automática", exact: true })).toBeVisible();
  const settings = await openSettings(page, "Atalhos");
  await expect(settings.getByText(/^Segure para ditar e solte para concluir/)).toBeVisible();
  await expect(settings.getByRole("heading", { name: "Atalhos do aplicativo", exact: true })).toBeVisible();
  await expect(settings.getByRole("button", { name: /^(Reescrever|Traduzir) texto selecionado$/ })).toHaveCount(0);
  await expect(settings.getByRole("combobox", { name: "Serviço", exact: true })).toHaveCount(0);
  await navigate(page, "Ditado");
  await expect(page.getByRole("button", { name: "Limites e parada automática", exact: true })).toBeVisible();
});

test("settings organization: action Save and Cancel operate from the action catalog", async ({ page }) => {
  await navigate(page, "Ações");
  for (const [id, name] of [["rewrite", "Reescrita"], ["translation", "Tradução"]]) {
    await page.locator(`#text-action-${id}`).getByRole("button", { name: "Editar ação", exact: true }).click();
    const editor = page.getByRole("dialog", { name: "Editar ação", exact: true });
    const instructions = editor.getByRole("textbox", { name: "Instruções da ação", exact: true });
    const original = await instructions.inputValue();
    await instructions.fill(`Cancelled ${name}`);
    await editor.getByRole("button", { name: "Cancelar", exact: true }).click();
    await page.locator(`#text-action-${id}`).getByRole("button", { name: "Editar ação", exact: true }).click();
    await expect(instructions).toHaveValue(original);
    await instructions.fill(`Saved ${name}`);
    await editor.getByRole("button", { name: "Salvar ação", exact: true }).click();
    await expect(editor.getByRole("button", { name: "Salvar ação", exact: true })).toBeDisabled();
    await editor.getByRole("button", { name: "Concluído", exact: true }).click();
  }
  const state = await page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
  for (const id of ["rewrite", "translation"]) expect(state.textActions.find((action: any) => action.id === id).prompt).toMatch(/^Saved /);
  });

  test("settings organization: local installations and cloud connections have separate controls", async ({ page }) => {
    const settings = await openSettings(page, "Modelos e serviços");
    await settings.getByRole("button", { name: "Serviços na nuvem" }).click();
    await expect(settings.locator("#cloud-services")).toBeVisible();
    await expect(settings.locator("#local-models")).toHaveCount(0);
    await settings.getByRole("button", { name: "Voltar" }).click();
    await settings.getByRole("button", { name: "Modelos locais", exact: true }).click();
    await expect(settings.locator("#cloud-services")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Usar este modelo", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Usar este modelo", exact: true }).click();
    await expect(settingsDialog(page).getByRole("heading", { name: "Transcrição de áudio", exact: true })).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Serviço", exact: true })).toContainText("Local Whisper");
    await navigate(page, "Modelos e serviços");
    await page.getByRole("button", { name: "Serviços na nuvem" }).click();
    await expect(settings.locator("#cloud-services")).toBeVisible();
    await expect(settings.locator("#local-models")).toHaveCount(0);
  });

  test("settings organization: a completed local selection preserves a later tab choice", async ({ page }) => {
    const settings = await openSettings(page, "Modelos e serviços");
    await page.getByRole("button", { name: "Modelos locais", exact: true }).click();
    const profiles = settings.getByRole("button", { name: "Modelos das ações" });
    let release!: () => void;
    let started!: () => void;
    const held = new Promise<void>(resolve => { release = resolve; });
    const entered = new Promise<void>(resolve => { started = resolve; });
    const usesLocalModel = (request: Request) => {
      const command = request.postDataJSON();
      return command?.method === "savePreference" && command.args?.[0] === "useLocalAsr";
    };
    await page.route("**/__test_rpc", async route => {
      if (usesLocalModel(route.request())) { started(); await held; }
      await route.fallback();
    });
    const reply = page.waitForResponse(response =>
      response.url().endsWith("/__test_rpc") && usesLocalModel(response.request()));
    try {
      await settings.getByRole("button", { name: "Usar este modelo", exact: true }).click();
      await entered;
      await settings.getByRole("button", { name: "Voltar" }).click();
      await profiles.click();
    } finally { release(); }
    await (await reply).finished();
    await expect(settings.getByRole("heading", { name: "Modelos das ações" })).toBeVisible();
    await expect(settings.getByRole("button", { name: "Editar perfil de Reescrita" })).toBeVisible();
    await settings.getByRole("button", { name: "Configurar revisão na nuvem", exact: true }).click();
    await expect(settings.getByRole("combobox", { name: "Contexto da revisão", exact: true })).toContainText("Ditado na nuvem");
    await page.evaluate(() => (window as any).__testDesktop.window("recording-setup", "services:groq"));
    await expect(settings.getByRole("heading", { name: "Serviços na nuvem", exact: true })).toBeVisible();
    await expect(settings.getByRole("combobox", { name: "Serviço na nuvem" })).toContainText("Groq");
    const sections = settings.locator(".settings-dialog-content section");
    await expect(sections.first()).toHaveAttribute("id", "cloud-services");
  });

  test("settings organization: local cleanup setup opens and activates the local review context", async ({ page }) => {
    await openTranscriptionSettings(page);
    await page.getByRole("combobox", { name: "Serviço", exact: true }).click();
    await page.getByRole("option", { name: "Local Whisper", exact: true }).click();
    await expect(page.getByRole("combobox", { name: "Serviço", exact: true })).toContainText("Local Whisper");
    await openReviewSettings(page);
    await expect(page.getByRole("combobox", { name: "Contexto da revisão", exact: true })).toContainText("Transcrição local");
    const localReview = page.getByRole("switch", { name: "Ativar revisão por IA", exact: true });
    if (await localReview.isChecked()) await localReview.click();
    await expect(localReview).not.toBeChecked();
    await navigate(page, "Estilo");
    await page.getByRole("combobox", { name: "Após o ditado", exact: true }).click();
    await page.getByRole("option", { name: "Melhorar a clareza", exact: true }).click();
    const openReview = page.getByRole("button", { name: "Configurar revisão", exact: true });
    await openReview.click();
    const reviewTab = settingsDialog(page).getByRole("heading", { name: "Edição do ditado", exact: true });
    await expect(reviewTab).toBeVisible();
    await expect(reviewTab).toBeFocused();
    await expect(page.getByRole("combobox", { name: "Contexto da revisão", exact: true })).toContainText("Transcrição local");
    await localReview.click();
    await expect(localReview).toBeChecked();
    await closeSettings(page);
    await expect(page.getByRole("combobox", { name: "Após o ditado", exact: true })).toContainText("Melhorar a clareza");
    await expect(page.getByText("Conecte o serviço de revisão para melhorar a clareza.", { exact: true })).toBeVisible();
    await expect(openReview).toBeFocused();
  });

  test("contextual confirmation: Settings Save leaves a committed snippet intact", async ({ page }) => {
    await navigate(page, "Snippets");
    await addLibraryEntry(page, false, "draft trigger", "Keep this library draft unsaved.");
    const dialog = await openSettings(page, "Privacidade");
    const history = dialog.getByRole("switch", { name: "Salvar histórico", exact: true });
    if (!await history.isChecked()) await history.click();
    await expect(history).toBeChecked();
    await dialog.getByRole("spinbutton", { name: "Retenção do histórico", exact: true }).fill("31");
    await dialog.getByRole("button", { name: "Fechar", exact: true }).click();
    await expect(dialog.getByRole("status").filter({ hasText: "Há alterações não salvas" })).toBeVisible();
    await dialog.getByRole("button", { name: "Salvar alterações", exact: true }).click();
    await expect(dialog).toBeHidden();
    await expect(page.getByText("draft trigger", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Salvar alterações", exact: true })).toBeHidden();
    await page.reload(); await navigate(page, "Snippets");
    await expect(page.getByText("draft trigger", { exact: true })).toBeVisible();
    const reopened = await openSettings(page, "Privacidade");
    await expect(reopened.getByRole("spinbutton", { name: "Retenção do histórico", exact: true })).toHaveValue("31");
  });

  test("responsive account: pending microphone work does not disable sign-in", async ({ page }) => {
    await navigate(page, "Ditado");
    let release!: () => void;
    let started!: () => void;
    const held = new Promise<void>(resolve => { release = resolve; });
    const entered = new Promise<void>(resolve => { started = resolve; });
    await page.route("**/__test_rpc", async route => {
      if (route.request().postDataJSON().method === "testMicrophone") { started(); await held; }
      await route.fallback();
    });

  try {
    await page.getByRole("button", { name: "Testar microfone", exact: true }).click();
    await entered;
    await navigate(page, "Conta Clarify");
    await page.getByRole("button", { name: "Continuar com e-mail", exact: true }).click();
    await page.getByRole("textbox", { name: "E-mail", exact: true }).fill("test@example.test");
    await expect(page.getByRole("button", { name: "Continuar", exact: true })).toBeEnabled();
  } finally { release(); }
});

test.describe("OpenCode AI review service", () => {
  test.use({ settingsScenario: { personalCatalog: true } });

  test("selects OpenCode for AI review only after choosing a catalog model", async ({ page }) => {
    await openReviewSettings(page);
    const snapshot = () => page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
    const before = await snapshot();
    const service = page.getByRole("combobox", { name: "Serviço", exact: true });
    await service.click();
    await page.getByRole("option", { name: "OpenCode (free models)", exact: true }).click();
    await expect(service).toContainText("OpenCode");
    expect((await snapshot()).routeProviderId).toBe(before.routeProviderId);
    const model = page.getByRole("combobox", { name: "Modelo", exact: true });
    await model.click();
    await page.getByPlaceholder("Buscar modelo…").fill("fixture-free-b");
    await page.getByRole("option", { name: "opencode/fixture-free-b", exact: true }).click();
    await expect(model).toContainText("opencode/fixture-free-b");
    const saved = await snapshot();
    expect([saved.routeProviderId, saved.routeModelId]).toEqual(["opencode", "opencode/fixture-free-b"]);
    expect(saved.routeEnabled).toBe(before.routeEnabled);
  });
});

test.describe("OpenCode cloud service", () => {
  test.use({ settingsScenario: { personalCatalog: true, personalRuntimeMissing: true } });

  test("loads and saves an OpenCode model for a processing profile", async ({ page }) => {
    await navigate(page, "Modelos e serviços");
    await page.getByRole("button", { name: "Modelos das ações", exact: true }).click();
    await page.getByRole("button", { name: "Editar perfil de Reescrita", exact: true }).click();
    const profile = page.getByRole("dialog", { name: "Perfil de processamento", exact: true });
    await profile.getByRole("combobox", { name: "Serviço do perfil", exact: true }).click();
    await page.getByRole("option", { name: "OpenCode (free models)", exact: true }).click();
    await profile.getByRole("combobox", { name: "Modelo do perfil", exact: true }).click();
    await page.getByPlaceholder("Buscar modelo do perfil…").fill("fixture-free-b");
    await page.getByRole("option", { name: "opencode/fixture-free-b", exact: true }).click();
    await profile.getByRole("button", { name: "Salvar perfil", exact: true }).click();
    await expect(profile).toBeHidden();
    const state = await page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
    expect(state.textActionProfiles.find((entry: { id: string }) => entry.id === "legacy-rewrite")).toMatchObject({
      providerId: "opencode", modelId: "opencode/fixture-free-b",
    });
  });

  test("connects to free models without an API key", async ({ page }, testInfo) => {
    await navigate(page, "Modelos e serviços");
    await page.getByRole("button", { name: "Serviços na nuvem" }).click();
    const cloud = page.locator("#cloud-services");
    const select = cloud.getByRole("combobox", { name: "Serviço na nuvem", exact: true });
    await select.click();
    await page.getByRole("option", { name: "OpenCode (free models)", exact: true }).click();
    await expect(cloud.getByLabel("Chave de API", { exact: true })).toHaveCount(0);
    await expect(cloud.getByText("Download necessário", { exact: true })).toBeVisible();
    await cloud.getByRole("button", { name: "Instalar e conectar OpenCode" }).click();
    await expect(cloud.getByRole("status")).toHaveText("Conectado");
    await page.setViewportSize({ width: 640, height: 520 });
    await expect(cloud.getByRole("button", { name: "Consultar modelos gratuitos" })).toBeVisible();
    await cloud.screenshot({ path: testInfo.outputPath("opencode-cloud.png") });
    await cloud.getByRole("button", { name: "Abrir modelos das ações", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Modelos das ações", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Editar perfil de Reescrita", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Voltar" }).click();
    await page.getByRole("button", { name: "Serviços na nuvem", exact: true }).click();
    await select.click();
    await page.getByRole("option", { name: "OpenAI", exact: true }).click();
    await expect(cloud.getByLabel("Chave de API", { exact: true })).toBeVisible();
  });
});

test("provider selection: pending selection cannot transfer a key typed for the visible provider", async ({ page }) => {
  await navigate(page, "Modelos e serviços");
    await page.getByRole("button", { name: "Serviços na nuvem" }).click();
  const provider = page.getByRole("combobox", { name: "Serviço na nuvem", exact: true });
  const key = page.getByLabel("Chave de API", { exact: true });
  await expect(key).toBeEnabled();
  let release!: () => void;
  let started!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  const entered = new Promise<void>(resolve => { started = resolve; });
  await page.route("**/__test_rpc", async route => {
    if (route.request().postDataJSON().method === "selectProvider") { started(); await held; }
    await route.fallback();
  });
  try {
    await provider.click();
    await page.getByRole("option", { name: "OpenAI", exact: true }).click();
    await entered;
    await expect(settingsDialog(page).getByRole("button", { name: "Ditado", exact: true })).toBeEnabled();
    // Either bind edits to the displayed provider or guard these inputs during selection.
    if (await key.isEnabled()) await key.fill("sk_test_only_visible_provider");
  } finally { release(); }
  await expect(provider).toContainText("OpenAI");
  await expect(key).toBeEnabled();
  await expect(key).toHaveValue("");
});

test("practice preserves drafts and permits the window close confirmation", async ({ page }) => {
  await openReviewSettings(page);
  await page.getByRole("textbox", { name: "Instruções", exact: true }).fill("Keep this draft through practice.");
  await navigate(page, "Geral");
  await page.getByRole("button", { name: "Praticar ditado", exact: true }).click();
  await page.getByRole("button", { name: "Fechar janela", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Alterações não salvas", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Continuar editando", exact: true }).click();
  await page.getByRole("button", { name: "Pular prática", exact: true }).click();
  await expect(settingsDialog(page)).toBeVisible();
  await openReviewSettings(page);
  await expect(page.getByRole("textbox", { name: "Instruções", exact: true })).toHaveValue("Keep this draft through practice.");
});

test("Mac dictation setup reacts to a grant without window focus and offers a native drag guide", async ({ page }, testInfo) => {
  await page.evaluate(() => {
    const desktop = window.clarifyDesktop!;
    const call = desktop.call.bind(desktop);
    const windowAction = desktop.window.bind(desktop);
    const testWindow = window as any;
    const actions: unknown[] = [];
    testWindow.__permissionActions = actions;
    const permissions = { accessibility: "settings", microphone: "request" };
    desktop.dragInstalledApp = () => { actions.push("drag"); };
    desktop.window = (method, value) => {
      if (method === "canDragInstalledApp") return Promise.resolve(true);
      if (method === "showPermissionGuide" || method === "dismissPermissionGuide") {
        actions.push([method, value ?? null]);
        return Promise.resolve();
      }
      return windowAction(method, value);
    };
    testWindow.__grantAccessibility = () => {
      permissions.accessibility = "allowed";
      testWindow.__testDesktop.state({ event: "settings", state: { dictationPermissions: { ...permissions }, inputMonitoringStatus: "allowed" } });
    };
    let shortcutTest = "idle";
    testWindow.__shortcutTest = () => shortcutTest;
    testWindow.__simulateShortcut = () => {
      shortcutTest = "passed";
      testWindow.__testDesktop.state({
        event: "settings", state: { practiceState: { open: true, phase: "ready", shortcutTest } },
      });
    };
    desktop.call = async (channel, method, args) => {
      if (channel !== "settings") return call(channel, method, args);
      let forwardedMethod = method, forwardedArgs = args;
      if (method === "dictationPermissionCommand") {
        if (args[0] === "microphone") permissions.microphone = "allowed";
        forwardedMethod = "snapshot";
        forwardedArgs = [];
      }
      if (method === "practiceCommand" && ["test-shortcut", "leave-shortcut", "finish-shortcut"].includes(String(args[0]))) {
        shortcutTest = args[0] === "test-shortcut" ? "listening" : args[0] === "finish-shortcut" ? "complete" : "idle";
        forwardedMethod = "snapshot";
        forwardedArgs = [];
      }
      const result = await call<Record<string, any>>("settings", forwardedMethod, forwardedArgs);
      if (!result || !("dictationPermissions" in result)) return result as any;
      return {
        ...result,
        practiceState: { ...result.practiceState, shortcutTest },
        dictationPermissions: { ...permissions },
        inputMonitoringStatus: permissions.accessibility === "allowed" ? "allowed" : "request",
      } as any;
    };
  });
  await navigate(page, "Geral");
  await page.getByRole("button", { name: "Praticar ditado", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Permissões para ditar" })).toBeFocused();
  const next = page.getByRole("button", { name: "Continuar", exact: true });
  await expect(next).toBeDisabled();
  await page.keyboard.press("Tab");
  const microphone = page.getByRole("button", { name: "Permitir microfone", exact: true });
  await expect(microphone).toBeFocused();
  await microphone.click();
  await expect(next).toBeEnabled();
  const accessibility = page.getByRole("button", { name: "Abrir Ajustes de Acessibilidade", exact: true });
  await accessibility.focus();
  await page.keyboard.press("Enter");
  const icon = page.getByRole("img", { name: "Ícone do Clarify para arrastar" });
  await expect(icon).toBeVisible();
  await icon.dispatchEvent("dragstart");
  await expect.poll(() => page.evaluate(() => (window as any).__permissionActions)).toEqual([
    ["showPermissionGuide", { permission: "accessibility", locale: "pt" }], "drag",
  ]);
  await page.setViewportSize({ width: 640, height: 480 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(page.locator(".permission-help")).toHaveCSS("animation-name", "none");
  await page.getByRole("button", { name: "Verificar acesso" }).click();
  await expect(page.getByText(/O macOS ainda não confirmou o acesso/)).toBeInViewport({ ratio: 1 });
  const permissions = await page.locator(".permission-list").boundingBox();
  expect((await next.boundingBox())!.y).toBeGreaterThanOrEqual(permissions!.y + permissions!.height);
  await page.screenshot({ path: testInfo.outputPath("permissions-help.png") });
  await page.evaluate(() => (window as any).__grantAccessibility());
  await expect(icon).toHaveCount(0);
  await expect(page.getByText("Acesso permitido", { exact: true })).toHaveCount(3);
  await expect(next).toBeFocused();
  await expect(next).toBeInViewport({ ratio: 1 });
  await next.click();
  await expect(page.getByRole("heading", { name: "Teste o microfone" })).toBeFocused();
  await next.click();
  await expect(page.getByRole("heading", { name: "Escolha o idioma" })).toBeFocused();
  await next.click();
  await expect(page.getByRole("heading", { name: "Teste o atalho" })).toBeFocused();
  await expect(next).toBeDisabled();
  await expect.poll(() => page.evaluate(() => (window as any).__shortcutTest())).toBe("listening");
  await expect(page.getByText("Aguardando seu atalho")).toBeVisible();
  await expect(page.getByRole("button", { name: "Revisar permissões" })).toHaveCount(0);
  await page.evaluate(() => (window as any).__simulateShortcut());
  await expect(page.getByText("Atalho reconhecido")).toBeVisible();
  await next.click();
  await expect(page.getByRole("heading", { name: /Segure .* e leia esta frase/ })).toBeFocused();
  await page.setViewportSize({ width: 352, height: 164 });
  await page.goto("/?surface=permission-guide&locale=pt");
  await expect(page.getByRole("heading", { name: "Ative o Clarify nos Ajustes" })).toBeVisible();
  await expect(page.locator(".permission-guide-drag")).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("button", { name: "Fechar" })).toBeInViewport();
  await page.screenshot({ path: testInfo.outputPath("permissions-floating-guide.png") });
});

test("onboarding permissions request Input Monitoring alongside microphone and Accessibility", async ({ page }) => {
  await page.evaluate(() => {
    const desktop = window.clarifyDesktop!;
    const call = desktop.call.bind(desktop);
    const dictationPermissions = { accessibility: "settings", microphone: "allowed" };
    let status = "request";
    const testWindow = window as any;
    testWindow.__inputMonitoringRequests = [];
    desktop.call = async (channel, method, args) => {
      if (channel !== "settings") return call(channel, method, args);
      if (method !== "inputMonitoringCommand") {
        const result = await call<object>(channel, method, args);
        return result && "inputMonitoringStatus" in result ? { ...result, dictationPermissions, inputMonitoringStatus: status } as any : result as any;
      }
      const [action] = args;
      testWindow.__inputMonitoringRequests.push(action);
      if (action === "request") status = "settings";
      if (action === "check") status = "allowed";
      return { ...await call<object>("settings", "snapshot", []), dictationPermissions, inputMonitoringStatus: status } as any;
    };
    testWindow.__testDesktop.state({ event: "settings", state: { dictationPermissions, inputMonitoringStatus: status } });
  });
  await navigate(page, "Geral");
  await page.getByRole("button", { name: "Praticar ditado", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Permissões para ditar" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Abrir Ajustes de Acessibilidade" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Captar sua voz" })).toBeVisible();
  const request = page.getByRole("button", { name: "Permitir atalhos globais" });
  await expect(request).toBeVisible();
  await request.click();
  await page.getByRole("button", { name: "Abrir Ajustes do Monitoramento de Entrada" }).click();
  await expect.poll(() => page.evaluate(() => (window as any).__inputMonitoringRequests)).toEqual(["request", "open"]);
  await expect(page.getByRole("button", { name: "Reabrir Ajustes" })).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  const shortcuts = page.locator(".permission-card").filter({ has: page.getByRole("heading", { name: "Ditar com atalhos em outros apps" }) });
  await expect(shortcuts.getByRole("status")).toHaveText("Acesso permitido");
});

test("modifier and side mouse shortcuts can be captured and saved", async ({ page }) => {
  await navigate(page, "Atalhos");
  const recording = page.locator(".shortcut").first();
  await recording.click();
  const captureAction = () => page.evaluate(async () => (await (window as any).__testSettings({ method: "snapshot", args: [] })).hotkeyCaptureAction);
  await expect.poll(captureAction).toBe("recording_hotkey");
  await page.getByRole("textbox", { name: "Novo atalho" }).press("Control");
  await expect(recording).toHaveText("Ctrl");
  await expect.poll(captureAction).toBe("");
  await recording.click();
  await page.getByRole("textbox", { name: "Novo atalho" }).press("Meta");
  await expect(recording).toHaveText("Win");
  await recording.click();
  const field = page.getByRole("textbox", { name: "Novo atalho" });
  await field.click();
  await expect(page.getByRole("dialog", { name: "Definir atalho", exact: true })).toBeVisible();
  await field.dispatchEvent("mousedown", { button: 3, buttons: 8 });
  await expect(page.getByRole("dialog", { name: "Definir atalho", exact: true })).toBeVisible();
  await field.dispatchEvent("mouseup", { button: 3 });
  await expect(recording).toHaveText("Mouse 4");
  await recording.click();
  await page.getByRole("textbox", { name: "Novo atalho" }).press("Escape");
  await expect(page.getByRole("dialog", { name: "Definir atalho", exact: true })).toBeHidden();
  await expect.poll(captureAction).toBe("");
  await expect(page.getByRole("button", { name: "Salvar alterações", exact: true })).toBeHidden();
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "Histórico", exact: true })).toBeVisible({ timeout: 30000 });
  await navigate(page, "Atalhos");
  await expect(page.locator(".shortcut").first()).toHaveText("Mouse 4");
});

test("macOS accepts a native Fn shortcut from the focused capture field", async ({ page }) => {
  await page.evaluate(() => {
    Object.defineProperty(navigator, "userAgent", { value: "Mozilla/5.0 (Macintosh)" });
  });
  await navigate(page, "Atalhos");
  const recording = page.locator(".shortcut").first();
  await recording.click();
  const field = page.getByRole("textbox", { name: "Novo atalho" });
  await expect(field).toBeFocused();
  await page.evaluate(() => (window as any).__testDesktop.state({
    event: "settings", state: { inputMonitoringStatus: "request" },
  }));
  const dialog = page.getByRole("dialog", { name: "Definir atalho" });
  await expect(dialog.getByText("O macOS precisa da sua autorização para atalhos com Fn ou só modificadores.")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Permitir atalhos globais" })).toHaveCount(0);
  await expect(field).toBeFocused();
  await page.evaluate(() => (window as any).__testDesktop.state({
    event: "settings", state: { inputMonitoringStatus: "allowed", nativeHotkeyCapture: { active: true } },
  }));
  await expect(page.getByText("Pressione e solte o atalho.")).toBeVisible();
  await page.keyboard.press("Control");
  await expect(field).toBeFocused();
  await page.evaluate(() => (window as any).__testDesktop.state({
    event: "settings", state: {
      nativeHotkeyCapture: { active: true, serial: 1, shortcut: { modifiers: ["fn"], key: "ALT" } },
    },
  }));
  await expect(recording).toHaveText("FnOption");
  await expect(field).toBeHidden();
  await expect(recording).toBeFocused();
});

test("cancelled shortcut capture rejects retained keyboard and mouse events", async ({ page }) => {
  await navigate(page, "Atalhos");
  const recording = page.locator(".shortcut").first();
  const original = await recording.textContent();
  const changes: unknown[] = [];
  let releaseCancel!: () => void;
  let cancelStarted = false;
  const cancelGate = new Promise<void>(resolve => { releaseCancel = resolve; });
  await page.route("**/__test_rpc", async route => {
    const request = route.request().postDataJSON();
    if (request.method === "setHotkey" || (request.method === "savePreference" && request.args?.[0] === "setHotkey")) changes.push(request.args);
    if (request.method === "cancelHotkeyCapture") {
      cancelStarted = true;
      await cancelGate;
    }
    await route.fallback();
  });
  const popup = page.getByRole("dialog", { name: "Definir atalho", exact: true });
  let finishTransition: (() => Promise<void>) | undefined;
  try {
    await recording.click();
    await expect(popup).not.toHaveAttribute("data-starting-style", "");
    const transition = await popup.evaluateHandle(async element => {
      await Promise.all(element.getAnimations().map(animation => animation.finished));
      // Keep exit completion under test control, even when CSS transitions finish early.
      const held = element.animate([{ outlineOffset: "0px" }, { outlineOffset: "0px" }], { duration: 1 });
      held.pause();
      return held;
    });
    finishTransition = async () => {
      await transition.evaluate(animation => animation.finish());
      await transition.dispose();
    };
    const field = page.getByRole("textbox", { name: "Novo atalho" });
    await field.press("Escape");
    await expect.poll(() => cancelStarted).toBe(true);
    await field.dispatchEvent("keydown", { key: "k", ctrlKey: true });
    releaseCancel();
    const closed = page.locator('[data-slot="dialog-popup"][data-ending-style]');
    await expect(closed).toHaveCount(1);
    // A queued event must not use a handler retained for the closing animation.
    await closed.locator("input").dispatchEvent("mouseup", { button: 3 });
    await page.waitForResponse(response => response.request().postDataJSON()?.method === "poll");
    expect(changes).toEqual([]);
    await expect(recording).toHaveText(original!);
    await expect(closed).toHaveAttribute("inert", "");
    await expect(closed.locator("input")).not.toBeFocused();
    await page.keyboard.press("Control+k");
    await expect(page.getByRole("dialog", { name: "Definir atalho", exact: true })
      .and(page.locator(":not([inert]):not([data-ending-style])"))).toHaveCount(0);
  } finally {
    releaseCancel();
    await finishTransition?.();
  }
  await expect(popup).toHaveCount(0);
});

test("editable fields expose their guidance to assistive technology", async ({ page }) => {
  await navigate(page, "Privacidade");
  const history = page.getByRole("switch", { name: "Salvar histórico", exact: true });
  await expect(history).toHaveAccessibleDescription("Mantenha suas transcrições neste computador.");
  if (!(await history.isChecked())) await history.click();
  await expect(history).toBeChecked();
  const retention = page.getByRole("spinbutton", { name: "Retenção do histórico", exact: true });
  await expect(retention).toHaveAccessibleDescription("Em dias. Deixe vazio para não definir um prazo.");
  await page.getByText("Retenção do histórico", { exact: true }).click();
  await expect(retention).toBeFocused();
});

test("instruction placeholders meet normal-text contrast", async ({ page }) => {
  await openReviewSettings(page);
  const contrast = await page.getByRole("textbox", { name: "Instruções", exact: true }).evaluate(element => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    const context = canvas.getContext("2d")!;
    const rgba = (color: string) => {
      context.clearRect(0, 0, 1, 1);
      context.fillStyle = color;
      context.fillRect(0, 0, 1, 1);
      return [...context.getImageData(0, 0, 1, 1).data];
    };
    const blend = (front: number[], back: number[]) => {
      const alpha = front[3] / 255;
      return front.slice(0, 3).map((channel, index) => channel * alpha + back[index] * (1 - alpha)).concat(255);
    };
    const ancestors: Element[] = [];
    for (let node: Element | null = element; node; node = node.parentElement) ancestors.unshift(node);
    const background = ancestors.reduce((back, node) => blend(rgba(getComputedStyle(node).backgroundColor), back), [255, 255, 255, 255]);
    const placeholder = getComputedStyle(element, "::placeholder");
    const ink = rgba(placeholder.color);
    ink[3] *= Number(placeholder.opacity);
    const luminance = (color: number[]) => {
      const values = color.slice(0, 3).map(value => {
        const channel = value / 255;
        return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
      });
      return values[0] * 0.2126 + values[1] * 0.7152 + values[2] * 0.0722;
    };
    const foreground = luminance(blend(ink, background));
    const backdrop = luminance(background);
    return (Math.max(foreground, backdrop) + 0.05) / (Math.min(foreground, backdrop) + 0.05);
  });
  expect(contrast).toBeGreaterThanOrEqual(4.5);
});

test("automatic updates persist immediately without a save step", async ({ page }) => {
  await navigate(page, "Sistema");
  const toggle = page.getByRole("switch", { name: "Atualização automática", exact: true });
  await expect(toggle).not.toBeChecked();
  const saved = page.waitForResponse(response => response.url().endsWith("/__test_rpc") && response.request().postDataJSON()?.method === "savePreference");
  await toggle.click(); await saved;
  await expect(toggle).toBeChecked();
  await expect(page.getByRole("button", { name: "Salvar alterações" })).toBeHidden();
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "Histórico", exact: true })).toBeVisible({ timeout: 30000 });
  await navigate(page, "Sistema");
  await expect(toggle).toBeChecked();
  await expect(page.getByRole("button", { name: "Verificar atualizações" })).toBeDisabled();
  await page.setViewportSize({ width: 640, height: 520 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(640);
});

test("manual update is available in System and explains the pending restart", async ({ page }, testInfo) => {
  await navigate(page, "Sistema");
  await page.screenshot({ path: testInfo.outputPath("update-before.png") });
  const snapshot = await page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
  let installs = 0;
  const waiting = "Feche a janela do Clarify para aplicar a atualização.";
  await page.route("**/__test_rpc", async route => {
    const request = route.request().postDataJSON();
    if (!["poll", "installUpdate"].includes(request.method)) return route.fallback();
    if (request.method === "installUpdate") installs++;
    await route.fulfill({ json: { id: request.id, result: {
      ...snapshot, updateSupported: true, updateAvailable: true,
      updateVersion: "0.19.0", updateBusy: false,
      updateStatus: installs ? waiting : "A versão 0.19.0 está disponível.",
    } } });
  });
  const install = page.getByRole("button", { name: "Instalar atualização 0.19.0", exact: true });
  await expect(install).toBeEnabled();
  await install.click();
  await expect(page.getByText(waiting, { exact: true })).toBeVisible();
  expect(installs).toBe(1);
  await page.screenshot({ path: testInfo.outputPath("update-ready.png") });
  await page.setViewportSize({ width: 640, height: 520 });
  await install.scrollIntoViewIfNeeded();
  await expect(install).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(640);
  await page.screenshot({ path: testInfo.outputPath("update-ready-compact.png") });
});

test("integrated titlebar stays compact and close preserves unsaved changes", async ({ page }) => {
  await expect(page.locator(".sidebar-brand")).toContainText("Clarify");
  await expect(page.locator(".sidebar-brand svg")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Minimizar", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Maximizar", exact: true })).toBeVisible();
  expect(await page.locator(".titlebar").evaluate(el => getComputedStyle(el).backgroundColor)).toBe(await page.locator(".settings-window").evaluate(el => getComputedStyle(el).backgroundColor));
  await openReviewSettings(page);
  await page.getByRole("textbox", { name: "Instruções", exact: true }).fill("Titlebar close draft");
  await page.evaluate(() => (window as any).__testDesktop.window("close"));
  await expect(page.getByRole("heading", { name: "Alterações não salvas" })).toBeVisible();
  await page.getByRole("button", { name: "Continuar editando" }).click();
  await page.screenshot({ path: "test-results/settings-titlebar.png" });
  await page.setViewportSize({ width: 640, height: 520 });
  await expect(page.locator(".titlebar").getByRole("button", { name: "Fechar janela", exact: true, includeHidden: true })).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(640);
  await page.screenshot({ path: "test-results/settings-titlebar-compact.png" });
});

test("page context stays in the header while tasks and Settings sections scroll", async ({ page }) => {
  const consoleErrors: string[] = [];
  page.on("console", message => { if (message.type() === "error") consoleErrors.push(message.text()); });
  await page.setViewportSize({ width: 640, height: 520 });
  for (const name of ["Início", "Estilo", "Ações", "Dicionário", "Snippets"]) {
      await navigate(page, name);
      const heading = page.getByRole("heading", { level: 1, name: workspaceTitle(name), exact: true });
      const scroll = page.locator(".scroll-area");
      await expect(heading).toBeVisible();
      expect(await heading.evaluate(el => !!el.closest(".scroll-area"))).toBe(true);
      const context = page.locator("aside nav").getByRole("button", { name: workspaceGroupFor(name) ?? name, exact: true });
      await expect(context).toHaveAttribute("aria-current", "page");
      const top = (await context.boundingBox())!.y;
      await scroll.evaluate(el => { el.scrollTop = 100; });
      expect((await context.boundingBox())!.y).toBe(top);
      await expect(page.getByRole("button", { name: "Fechar janela", exact: true })).toBeInViewport();
    }

  for (const name of ["Ditado", "Geral", "Modelos e serviços", "Atalhos", "Privacidade", "Conta Clarify"]) {
      const dialog = await openSettings(page, name);
      await expect(dialog.getByRole("heading", { level: 2, name: settingsSectionLabel(name), exact: true })).toBeVisible();
      await expect(dialog).not.toHaveAttribute("data-starting-style");
      await expect.poll(() => dialog.evaluate(element => element.getAnimations().filter(animation => animation.playState === "running").length)).toBe(0);
      const navigation = dialog.getByRole("navigation");
      const before = await navigation.boundingBox();
      await dialog.locator(".settings-dialog-content").evaluate(el => { el.scrollTop = 300; });
      expect(await navigation.boundingBox()).toEqual(before);
      await expect(dialog.getByRole("button", { name: "Fechar", exact: true })).toBeInViewport();
    }

  expect(consoleErrors).toEqual([]);
});

test("scroll boundaries cannot move the window chrome or sidebar", async ({ page }) => {
  await page.setViewportSize({ width: 640, height: 520 });
  await navigate(page, "Estilo");
  const area = page.locator(".scroll-area");
  const titlebar = page.locator(".titlebar");
  const nav = page.locator("#desktop-sidebar");
  const before = { titlebar: await titlebar.boundingBox(), nav: await nav.boundingBox() };
  await expect.poll(() => area.evaluate(el => getComputedStyle(el).overscrollBehaviorY)).toBe("none");
  for (const edge of [0, 100000]) {
    await area.evaluate((el, top) => { el.scrollTop = top; }, edge);
    await area.hover();
    await page.mouse.wheel(0, edge ? 1500 : -1500);
    await page.waitForTimeout(300);
    expect(await titlebar.boundingBox()).toEqual(before.titlebar);
    expect(await nav.boundingBox()).toEqual(before.nav);
    expect(await page.evaluate(() => ({ x: scrollX, y: scrollY, root: document.querySelector(".settings-window")!.scrollTop }))).toEqual({ x: 0, y: 0, root: 0 });
    await expect(page.getByRole("button", { name: "Fechar janela", exact: true })).toBeInViewport();
  }
  await titlebar.hover();
  await page.mouse.wheel(0, -1500);
  expect(await titlebar.boundingBox()).toEqual(before.titlebar);
});

test("review instructions use the Settings save footer", async ({ page }) => {
  const actions = settingsDialog(page).locator('[data-slot="dialog-footer"]');
  await expect(actions).toBeHidden();
  await openReviewSettings(page);
  const before = await page.locator(".scroll-area").boundingBox();
  await page.getByRole("textbox", { name: "Instruções", exact: true }).fill("Contextual text draft.");
  const editor = page.getByRole("textbox", { name: "Instruções", exact: true });
  const shell = await editor.locator("..").boundingBox();
  const panel = await editor.locator("xpath=ancestor::*[@data-slot='settings-group'][1]").boundingBox();
  expect(shell!.x).toBeGreaterThanOrEqual(panel!.x);
  expect(shell!.x + shell!.width).toBeLessThanOrEqual(panel!.x + panel!.width);
  await expect(actions).toBeVisible();
  expect(await actions.evaluate(element => !!element.closest(".settings-dialog"))).toBe(true);
  expect(await page.locator(".scroll-area").boundingBox()).toEqual(before);
  await actions.getByRole("button", { name: "Salvar alterações" }).click();
  await expect(actions).toBeHidden();
});

test("installed models: keyboard selection persists without save and survives reload", async ({ page }) => {
  await openTranscriptionSettings(page);
  await page.getByRole("combobox", { name: "Serviço", exact: true }).click();
  await page.getByRole("option", { name: "Local Whisper" }).click();
  await page.getByRole("combobox", { name: "Modelo", exact: true }).click();
  await page.getByPlaceholder("Buscar modelo…").fill("Medium");
  await expect(page.getByRole("option")).toHaveCount(1);
  const saved = page.waitForResponse(response => response.url().endsWith("/__test_rpc") && response.request().postDataJSON()?.method === "savePreference" && response.request().postDataJSON()?.args?.[0] === "setRouteModelId");
  await page.getByPlaceholder("Buscar modelo…").press("Enter"); await saved;
  await expect(page.getByRole("combobox", { name: "Modelo", exact: true })).toContainText("Medium");
  await expect(page.getByRole("button", { name: "Salvar alterações" })).toBeHidden();
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "Histórico", exact: true })).toBeVisible({ timeout: 30000 });
  await openTranscriptionSettings(page);
  await expect(page.getByRole("combobox", { name: "Modelo", exact: true })).toContainText("Medium");
});

test("picker resets search when reopened before its closing animation ends", async ({ page }) => {
  await openTranscriptionSettings(page);
  await page.getByRole("combobox", { name: "Serviço", exact: true }).click();
  await page.getByRole("option", { name: "Local Whisper" }).click();
  await expect(page.locator('[data-slot="combobox-popup"]')).toHaveCount(0);
  // Lengthen only the exit; the race starts after the opening fade finishes.
  await page.addStyleTag({ content: '[data-slot="combobox-popup"][data-ending-style] { transition: opacity 30s; opacity: 0; }' });
  const model = page.getByRole("combobox", { name: "Modelo", exact: true });
  const search = page.getByPlaceholder("Buscar modelo…");
  await model.click();
  await expect(page.locator('[data-slot="combobox-popup"]')).toHaveCSS("opacity", "1");
  await search.fill("Medium");
  await expect(page.getByRole("option")).toHaveCount(1);
  await search.press("Enter");
  await expect(page.locator('[data-slot="combobox-popup"][data-ending-style]')).toHaveCount(1);
  await model.click();
  await expect(search).toHaveValue("");
  await expect(page.getByRole("option", { name: /Whisper Base/ })).toBeVisible();
  await expect(page.locator('[data-slot="combobox-popup"]')).toHaveCSS("opacity", "1");
  await search.fill("Medium");
  await search.press("Escape");
  await expect(page.locator('[data-slot="combobox-popup"][data-ending-style]')).toHaveCount(1);
  await model.click();
  await expect(search).toHaveValue("");
  await page.getByRole("option", { name: /Whisper Base/ }).click();
  await expect(model).toContainText("Base");
});

test("draft prompt survives navigation; invalid retention cannot save", async ({ page }, testInfo) => {
  await openReviewSettings(page);
  await page.getByRole("textbox", { name: "Instruções" }).fill("Preserve every detail.");
  await navigate(page, "Privacidade");
  await page.getByRole("switch", { name: "Salvar histórico" }).click();
  await expect(page.getByRole("switch", { name: "Salvar histórico" })).toBeChecked();
  await page.getByRole("spinbutton", { name: "Retenção do histórico" }).fill("-1");
  await page.getByRole("button", { name: "Salvar alterações" }).click();
  await expect(settingsDialog(page).getByRole("alert")).toContainText("3650");
  await page.getByRole("spinbutton", { name: "Retenção do histórico" }).fill("31");
  await page.getByRole("button", { name: "Salvar alterações" }).click();
  await expect(page.getByRole("button", { name: "Salvar alterações" })).toBeHidden();
  await openReviewSettings(page);
  await expect(page.getByRole("textbox", { name: "Instruções" })).toHaveValue("Preserve every detail.");
  await page.screenshot({ path: testInfo.outputPath("settings-text-draft.png"), animations: "disabled" });
});

test("microphone preview stops on navigation", async ({ page }) => {
  await navigate(page, "Ditado");
  await page.getByRole("button", { name: "Testar microfone" }).click();
  await expect(page.getByRole("button", { name: "Parar teste" })).toBeVisible();
  await navigate(page, "Sistema"); await navigate(page, "Ditado");
  await expect(page.getByRole("button", { name: "Testar microfone" })).toBeVisible();
});

for (const width of [640, 820, 1040]) {
  test(`all pages fit in a ${width} pixel window`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 760 });
    for (const name of ["Ditado", "Estilo", "Ações", "Dicionário", "Snippets", "Início", "Geral", "Atalhos", "Modelos e serviços", "Privacidade", "Conta Clarify"]) {
      await navigate(page, name);
      const inSettings = await settingsDialog(page).isVisible();
      await expect((inSettings ? settingsDialog(page) : page).getByRole("heading", { level: inSettings ? 2 : 1, name: inSettings ? settingsSectionLabel(name) : workspaceTitle(name), exact: true })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      if (inSettings) {
        const bounds = (await settingsDialog(page).boundingBox())!;
        expect(bounds.x).toBeGreaterThanOrEqual(0); expect(bounds.y).toBeGreaterThanOrEqual(0);
        expect(bounds.x + bounds.width).toBeLessThanOrEqual(width); expect(bounds.y + bounds.height).toBeLessThanOrEqual(760);
      }
      await page.screenshot({ path: testInfo.outputPath(`${width}-${name}.png`), animations: "disabled" });
    }
  });
}

test("navigation preserves the page container, brightness and horizontal geometry", async ({ page }) => {
  await expect(page.locator(".page")).toBeVisible();
  await page.evaluate(() => {
    (window as any).__originalPage = document.querySelector(".page");
    (window as any).__navFrames = [];
    (window as any).__sampling = true;
    const sample = () => {
      if (!(window as any).__sampling) return;
      const button = document.querySelector("nav button")!;
      const area = document.querySelector(".page")!;
      (window as any).__navFrames.push({
        opacity: getComputedStyle(button).opacity,
        same: area === (window as any).__originalPage,
        width: area.getBoundingClientRect().width,
        animation: getComputedStyle(area).animationName,
      });
      requestAnimationFrame(sample);
    };
    sample();
  });
  for (const name of ["Estilo", "Dicionário", "Snippets", "Início", "Estilo"]) {
      await navigate(page, name);
      await expect(page.getByRole("heading", { level: 1, name: workspaceTitle(name) })).toBeVisible();
      await expect(page.locator(".page")).toBeVisible();
    }

  for (const name of ["Ações", "Início", "Estilo"]) {
      await navigate(page, name);
      await expect(page.getByRole("button", { name, exact: true }).filter({ visible: true })).toHaveAttribute("aria-current", "page");
      await expect(page.locator(".page")).toBeVisible();
    }

  const frames = await page.evaluate(() => {
    (window as any).__sampling = false;
    return (window as any).__navFrames as { opacity: string; same: boolean; width: number; animation: string }[];
  });
  expect(frames.length).toBeGreaterThan(5);
  expect(frames.filter(f => !f.same || f.opacity !== "1" || f.animation !== "none")).toEqual([]);
  expect(new Set(frames.map(f => f.width)).size).toBe(1);
});

test("sidebar width follows the desktop window breakpoints", async ({ page }) => {
  for (const [width, expected] of [[1040, 216], [820, 216], [640, 60]]) {
      await page.setViewportSize({ width, height: 740 });
      await expect.poll(() => page.locator("#desktop-sidebar").evaluate(element => element.getBoundingClientRect().width)).toBe(expected);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      await expect(page.getByRole("button", { name: "Fechar janela", exact: true })).toBeInViewport();
    }

});

test("advanced settings use keyboard disclosure and retain recording drafts when folded", async ({ page }, testInfo) => {
  await navigate(page, "Ditado");
  const trigger = page.getByRole("button", { name: "Limites e parada automática", exact: true });
  await expect(trigger).toHaveAttribute("aria-expanded", "false");
  const section = trigger.locator("xpath=ancestor::section[1]");
  await section.screenshot({ path: testInfo.outputPath("recording-options-closed.png"), animations: "disabled" });
  await trigger.focus();
  await page.keyboard.press("Enter");
  await expect(trigger).toHaveAttribute("aria-expanded", "true");
  await expect(trigger.locator("svg")).toHaveCSS("rotate", "90deg");
  const maximum = page.getByRole("spinbutton", { name: "Duração máxima (s)", exact: true });
  await maximum.fill("120");
  await trigger.focus();
  await page.keyboard.press("Space");
  await expect(trigger).toHaveAttribute("aria-expanded", "false");
  await expect(maximum).toBeHidden();
  await expect(trigger).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(maximum).toHaveValue("120");
  await section.screenshot({ path: testInfo.outputPath("recording-options-open.png"), animations: "disabled" });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(trigger.locator("svg")).toHaveCSS("transition-property", "none");
  await trigger.click();
  await expect(maximum).toBeHidden();
  await trigger.click();
  await expect(maximum).toHaveValue("120");
});

test("recording options stay in the new window and preserve drafts until save", async ({ page }) => {
  await navigate(page, "Ditado");
  const openLimits = async () => {
    const trigger = page.getByRole("button", { name: "Limites e parada automática", exact: true });
    if (await trigger.getAttribute("aria-expanded") !== "true") await trigger.click();
  };
  await page.getByText("Limites e parada automática", { exact: true }).click();
  await page.getByRole("spinbutton", { name: "Duração máxima (s)", exact: true }).fill("5");
  await page.getByRole("button", { name: "Salvar alterações" }).click();
  await expect(page.getByRole("alert")).toContainText("aviso");
  await page.getByRole("spinbutton", { name: "Duração máxima (s)", exact: true }).fill("120");
  await page.getByRole("switch", { name: "Parar após silêncio" }).click();
  await page.getByRole("spinbutton", { name: "Tempo de silêncio (s)", exact: true }).fill("1.5");
  await navigate(page, "Sistema");
  await navigate(page, "Ditado");
  await page.getByText("Limites e parada automática", { exact: true }).click();
  await expect(page.getByRole("spinbutton", { name: "Duração máxima (s)", exact: true })).toHaveValue("120");
  await page.getByRole("button", { name: "Salvar alterações" }).click();
  await expect(page.getByRole("button", { name: "Salvar alterações" })).toBeHidden();
  await expect(page.getByRole("status").filter({ hasText: "Alterações salvas" })).toBeVisible();
  await openLimits();
  await page.getByRole("spinbutton", { name: "Duração máxima (s)", exact: true }).fill("180");
  await settingsDialog(page).getByRole("button", { name: "Descartar", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Alterações não salvas", exact: true })).toBeHidden();
  await openLimits();
  await expect(page.getByRole("spinbutton", { name: "Duração máxima (s)", exact: true })).toHaveValue("120");
});

test("local cleanup and custom route settings are editable without legacy navigation", async ({ page }) => {
  await openReviewSettings(page);
  await page.getByRole("combobox", { name: "Contexto da revisão", exact: true }).click();
  await page.getByRole("option", { name: "Transcrição local", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "Contexto da revisão", exact: true })).toBeFocused();
  await openReviewSettings(page);
  await expect(page.getByRole("combobox", { name: "Contexto da revisão", exact: true })).toContainText("Transcrição local");
  await page.getByRole("textbox", { name: "Instruções", exact: true }).fill("Revisão local independente.");
  await page.getByText("Modelo e endereço personalizados", { exact: true }).click();
  await page.getByRole("textbox", { name: "ID do modelo", exact: true }).fill("custom-local-cleanup");
  await expect(page.getByRole("textbox", { name: "Instruções", exact: true })).toHaveValue("Revisão local independente.");
  await page.getByRole("button", { name: "Salvar alterações" }).click();
  await expect(page.getByRole("button", { name: "Salvar alterações" })).toBeHidden();
  await expect(page.getByRole("textbox", { name: "Instruções", exact: true })).toHaveValue("Revisão local independente.");
  await navigate(page, "Geral");
  await openReviewSettings(page);
  await page.getByRole("combobox", { name: "Contexto da revisão", exact: true }).click();
  await page.getByRole("option", { name: "Transcrição local", exact: true }).click();
  await openReviewSettings(page);
  await expect(page.getByRole("textbox", { name: "Instruções", exact: true })).toHaveValue("Revisão local independente.");
  await expect(page.getByRole("combobox", { name: "Modelo", exact: true })).toContainText("custom-local-cleanup");
});

test("model comparison tests the selected model without changing the saved route", async ({ page }) => {
  const snapshot = () => page.evaluate(() => (window as any).__testSettings({method: "snapshot", args: []}));
  const before = await snapshot();
  const dialog = await openSettings(page, "Modelos e serviços");
  const task = dialog.getByRole("button", { name: "Modelos locais", exact: true });
  await task.click();
  await expect(dialog.getByRole("combobox", { name: "Prioridade" })).toBeEnabled();
  await dialog.getByRole("button", { name: "Comparar modelos instalados" }).click();
  await expect(dialog.getByRole("status").filter({hasText: "32%"})).toContainText("Parakeet");
  await expect(dialog.getByRole("button", { name: "Ver modelo", exact: true })).toHaveCount(1);
  expect((await snapshot()).modelOverview).toEqual(before.modelOverview);
  await dialog.getByRole("button", { name: "Voltar", exact: true }).click();
  await expect(task).toBeFocused();
});

test("local model removal requires confirmation and cancel keeps the model", async ({ page }) => {
  await navigate(page, "Modelos e serviços");
  await page.getByRole("button", { name: "Modelos locais", exact: true }).click();
  await openDisclosure(page, "Opções do modelo local");
  await page.getByRole("button", { name: "Remover modelo", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Remover modelo local?", exact: true })).toContainText("reinstalá-lo");
  await page.getByRole("dialog", { name: "Remover modelo local?", exact: true }).getByRole("button", { name: "Cancelar", exact: true }).click();
  await expect(page.getByText("Instalado", { exact: true })).toBeVisible();
});

test("settings updates: pending telemetry does not leave local navigation busy", async ({ page }) => {
  let releasePoll!: () => void;
  let enteredPoll!: () => void;
  const held = new Promise<void>(resolve => { releasePoll = resolve; });
  const entered = new Promise<void>(resolve => { enteredPoll = resolve; });
  await page.route("**/__test_rpc", async route => {
    if (route.request().postDataJSON().method === "poll") {
      enteredPoll();
      await held;
    }
    await route.fallback();
  });
  try {
    await entered;
    await navigate(page, "Dicionário");
    await expect(page.getByRole("button", { name: /^Adicionar (termo|snippet)$/ })).toBeEnabled();
    await expect(page.locator("aside nav").getByRole("button", { name: "Início", exact: true })).toBeEnabled();
  } finally {
    releasePoll();
  }
});

test("settings updates: microphone telemetry stays compact with a full snippet library", async ({ page }) => {
  await page.evaluate(async () => {
    const entries = Array.from({ length: 512 }, (_, index) => ({
      trigger: `isolated phrase ${index}`,
      replacement: "x".repeat(4096),
      enabled: true,
      case_sensitive: false,
    }));
    await (window as any).__testSettings({
      method: "setSnippets", args: [entries, "local"],
    });
  });
  await openReviewSettings(page);
  await page.getByRole("textbox", { name: "Instruções", exact: true }).fill("Keep this draft during live telemetry.");
  await navigate(page, "Ditado");
  const telemetry: { bytes: number; level: number | undefined }[] = [];
  page.on("response", async response => {
    if (!response.url().endsWith("/__test_rpc")) return;
    const method = response.request().postDataJSON()?.method;
    if (method !== "snapshot" && method !== "poll") return;
    try {
      const body = await response.text();
      telemetry.push({ bytes: body.length, level: JSON.parse(body).result?.microphoneTestLevel });
    } catch { /* A response may finish after the page closes. */ }
  });
  await page.getByRole("button", { name: "Testar microfone", exact: true }).click();
  await expect(page.getByRole("button", { name: "Parar teste", exact: true })).toBeVisible();
  await expect.poll(() => telemetry.filter(sample => sample.bytes < 4096 && Number(sample.level) > 0).length).toBeGreaterThanOrEqual(3);
  await page.getByRole("button", { name: "Parar teste", exact: true }).click();
  await expect(page.getByRole("button", { name: "Testar microfone", exact: true })).toBeVisible();
  await openReviewSettings(page);
  await expect(page.getByRole("textbox", { name: "Instruções", exact: true })).toHaveValue("Keep this draft during live telemetry.");
});

test("repeated menus and dialogs return focus without retaining a modal lock", async ({ page }) => {
  await openTranscriptionSettings(page);
  const provider = page.getByRole("combobox", { name: "Serviço", exact: true });
  for (let cycle = 0; cycle < 8; cycle++) {
    await provider.click();
    const search = page.getByPlaceholder("Buscar serviço…");
    await search.fill("no such provider");
    await expect(page.getByRole("option")).toHaveCount(0);
    await search.press("Escape");
    await expect(provider).toBeFocused();
  }
  await openReviewSettings(page);
  const prompt = page.getByRole("textbox", { name: "Instruções", exact: true });
  const original = await prompt.inputValue();
  await prompt.fill("Repeated dialog draft.");
  const settings = settingsDialog(page);
  const close = settings.getByRole("button", { name: "Fechar", exact: true });
  for (let cycle = 0; cycle < 8; cycle++) {
    await close.click();
    const keepEditing = settings.getByRole("button", { name: "Continuar editando", exact: true });
    await expect(keepEditing).toBeVisible();
    await keepEditing.click();
    await expect(prompt).toHaveValue("Repeated dialog draft.");
  }
  await close.click();
  await settings.getByRole("button", { name: "Descartar", exact: true }).click();
  await expect(settings).toBeHidden();
  await openReviewSettings(page);
  await expect(prompt).toHaveValue(original);
});

test.describe(() => {
  test.use({ settingsScenario: { signedIn: true, librarySync: true } });
  test("snippets account: a private edit cannot follow a session change", async ({ page }) => {
    await navigate(page, "Snippets");
    await page.getByRole("button", { name: "Adicionar snippet", exact: true }).click();
    await page.locator("#library-trigger").fill("private phrase");
    await page.locator("#library-replacement").fill("Account draft");
    await page.evaluate(() => (window as any).__testSettings({ method: "accountCommand", args: ["logout", ""] }));
    await expect(page.getByRole("dialog")).toBeHidden();
    const saved = await page.evaluate(async () => (await (window as any).__testSettings({ method: "snapshot", args: [] })).snippets);
    expect(saved).toEqual([]);
  });
});

test("snippets: failed save keeps the editor for retry and never publishes a duplicate", async ({ page }) => {
  await navigate(page, "Snippets");
  await addLibraryEntry(page, false, "saved phrase", "Saved replacement");
  let reject = true;
  await page.route("**/__test_rpc", async route => {
    if (reject && route.request().postDataJSON().method === "save") {
      reject = false;
      return route.fulfill({ json: { error: "Write interrupted" } });
    }
    await route.fallback();
  });
  await page.getByRole("button", { name: "Editar snippet 1" }).click();
  const editor = page.getByRole("dialog");
  await editor.locator("#library-replacement").fill("New revision");
  const save = editor.getByRole("button", { name: "Salvar snippet" });
  await save.click();
  await expect(editor.getByRole("alert")).toContainText("Write interrupted");
  await expect(editor.locator("#library-trigger")).toHaveValue("saved phrase");
  await expect(editor.locator("#library-replacement")).toHaveValue("New revision");
  await save.click();
  await expect(editor).toBeHidden();
  await page.reload();
  await navigate(page, "Snippets");
  await expect(page.locator(".library-entry")).toHaveCount(1);
  await expect(page.locator(".library-entry")).toContainText("New revision");
});

test("Devices keeps the download separate from pairing and Home", async ({ page }, testInfo) => {
  const image = page.getByRole("img", { name: "QR para baixar o Clarify na App Store", exact: true });
  await expect(image).toHaveCount(0);
  await navigate(page, "Dispositivos");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(image).toBeHidden();
  await openDisclosure(page, "Baixar o aplicativo");
  await expect(image).toBeVisible();
  const demo = settingsDialog(page).locator(".mobile-device-guide .iphone-demo-camera");
  await expect(demo).toHaveCSS("animation-name", "none");
  await page.screenshot({ path: testInfo.outputPath("devices-download.png") });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await expect(demo).toHaveCSS("animation-iteration-count", "infinite");
});

test("dictionary: duplicate identity and edited search results stay focusable", async ({ page }) => {
  await navigate(page, "Dicionário");
  await addLibraryEntry(page, true, "Unrelated");
  await addLibraryEntry(page, true, "Straße");
  await page.getByRole("button", { name: /^Adicionar (termo|snippet)$/ }).click();
  await page.getByRole("textbox", { name: "Novo termo", exact: true }).fill("STRASSE");
  await page.getByRole("button", { name: /^Salvar (termo|snippet)$/ }).click();
  await expect(page.getByRole("alert")).toContainText("Este termo já está no dicionário.");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Buscar termos", exact: true }).click();
  await page.getByRole("searchbox", { name: "Buscar termos", exact: true }).fill("Straße");
  await page.getByRole("button", { name: "Editar termo 2", exact: true }).click();
  const term = page.getByRole("textbox", { name: "Termo 2", exact: true });
  await term.fill("Changed term");
  await expect(term).toBeFocused();
  await page.getByRole("button", { name: /^Salvar (termo|snippet)$/ }).click();
  const search = page.getByRole("searchbox", { name: "Buscar termos", exact: true });
  await expect(search).toHaveValue("Straße");
  await expect(page.getByText("Changed term", { exact: true })).toBeHidden();
  await search.press("Escape");
  await expect(page.getByRole("searchbox", { name: "Buscar termos", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Buscar termos", exact: true })).toBeFocused();
  await expect(page.getByText("Changed term", { exact: true })).toBeVisible();
});

for (const dictionary of [true, false]) {
  test(`${dictionary ? "dictionary" : "snippets"}: dialog cancel, selective flags, search and removal`, async ({ page }) => {
    await navigate(page, dictionary ? "Dicionário" : "Snippets");
    const add = page.getByRole("button", { name: /^Adicionar (termo|snippet)$/ });
    await add.click();
    const first = page.getByRole("textbox", { name: dictionary ? "Novo termo" : "Nova frase de ativação", exact: true });
    await expect(first).toBeFocused();
    await first.fill("Cancelled draft");
    // Host close requests bypass the inert titlebar while a modal is open.
    await page.locator(".window-close").evaluate(element => (element as HTMLButtonElement).click());
    await expect(page.getByRole("alert")).toContainText("Salve ou cancele antes de fechar.");
    await expect(first).toHaveValue("Cancelled draft");
    await page.keyboard.press("Escape");
    await expect(add).toBeFocused();
    await expect(page.getByRole("button", { name: "Salvar alterações", exact: true })).toBeHidden();
    await addLibraryEntry(page, dictionary, "Signature", "Name\n  Team\n");
    const save = page.getByRole("button", { name: "Salvar alterações", exact: true });
    await expect(save).toBeHidden();
    await editLibraryEntry(page, dictionary, "Changed text");
    await page.getByRole("button", { name: dictionary ? "Atualizar Dicionário" : "Atualizar Snippets", exact: true }).click();
    await page.getByRole("button", { name: dictionary ? "Editar termo 1" : "Editar snippet 1", exact: true }).click();
    await expect(page.getByRole("textbox", { name: dictionary ? "Termo 1" : "Texto do snippet 1", exact: true })).toHaveValue("Changed text");
    await page.keyboard.press("Escape");
    const flag = page.getByRole("switch", { name: dictionary ? "Usar termo 1" : "Usar snippet 1", exact: true });
    await flag.click(); await expect(flag).not.toBeChecked();
    await expect(save).toBeHidden();
    await page.getByRole("button", { name: dictionary ? "Editar termo 1" : "Editar snippet 1", exact: true }).click();
    await expect(page.getByRole("textbox", { name: dictionary ? "Termo 1" : "Texto do snippet 1", exact: true })).toHaveValue("Changed text");
    await expect(page.getByRole("dialog")).toHaveCSS("opacity", "1");
    for (const width of [1040, 820, 640]) {
          await page.setViewportSize({ width, height: 760 });
          expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
        }

    if (!dictionary) {
      await page.getByRole("switch", { name: "Diferenciar maiúsculas e minúsculas", exact: true }).click();
      await page.getByRole("button", { name: /^Salvar (termo|snippet)$/ }).click();
      await expect.poll(() => page.evaluate(async () => (await (window as any).__testSettings({ method: "snapshot", args: [] })).snippets[0].case_sensitive)).toBe(true);
      await expect(save).toBeHidden();
    } else await page.keyboard.press("Escape");
    const searchToggle = page.getByRole("button", { name: dictionary ? "Buscar termos" : "Buscar snippets", exact: true });
    const search = page.getByRole("searchbox", { name: dictionary ? "Buscar termos" : "Buscar snippets", exact: true });
    await expect(search).toHaveCount(0);
    await searchToggle.click();
    await expect(search).toBeFocused();
    await search.fill("absent");
    await expect(page.getByText(dictionary ? "Nenhum termo encontrado." : "Nenhum snippet encontrado.", { exact: true })).toBeVisible();
    await page.getByRole("heading", { level: 1, name: "Biblioteca", exact: true }).click();
    await expect(search).toHaveCount(0);
    await expect(page.getByText(dictionary ? "Changed text" : "Signature", { exact: true })).toBeVisible();
    await searchToggle.click();
    await expect(search).toHaveValue("");
    await search.fill("absent");
    await search.press("Escape");
    await expect(search).toHaveCount(0);
    await expect(searchToggle).toBeFocused();
    await page.getByRole("button", { name: dictionary ? "Remover termo 1" : "Remover snippet 1", exact: true }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Excluir" }).click();
    await expect(page.locator(".library-entry")).toHaveCount(0);
    await expect(save).toBeHidden();
  });

  settingsScenario({ signedIn: true, librarySync: true }, () => {
  test(`snippets account: ${dictionary ? "dictionary" : "snippets"} dialog clears when the session changes`, async ({ page }) => {
    await navigate(page, dictionary ? "Dicionário" : "Snippets");
    await page.getByRole("button", { name: /^Adicionar (termo|snippet)$/ }).click();
    await page.getByRole("textbox", { name: dictionary ? "Novo termo" : "Nova frase de ativação", exact: true }).fill("Private draft");
    await page.evaluate(() => (window as any).__testSettings({ method: "accountCommand", args: ["logout", ""] }));
    await expect(page.getByRole("dialog")).toBeHidden();
    await page.getByRole("button", { name: /^Adicionar (termo|snippet)$/ }).click();
    await expect(page.getByRole("textbox", { name: dictionary ? "Novo termo" : "Nova frase de ativação", exact: true })).toHaveValue("");
    await expect(page.getByRole("button", { name: /^Salvar (termo|snippet)$/ })).toBeDisabled();
  });

  test(`snippets account: sync-import keeps local ${dictionary ? "dictionary" : "snippets"} text and remote additions`, async ({ page }) => {
    await navigate(page, dictionary ? "Dicionário" : "Snippets");
    await addLibraryEntry(page, dictionary, "Base term", "Base replacement");
    const save = page.getByRole("button", { name: "Salvar alterações", exact: true });
    await expect(save).toBeHidden();
    await editLibraryEntry(page, dictionary, "Local unsaved revision");
    await page.evaluate(() => fetch("/__test_rpc", { method: "POST", body: JSON.stringify({ method: "testArmLibrarySync", args: [] }) }));
    await page.getByRole("switch", { name: dictionary ? "Usar termo 1" : "Usar snippet 1", exact: true }).click();
    await expect(page.getByText(dictionary ? "Remote term" : "Remote replacement", { exact: true })).toBeVisible();
    await expect(save).toBeHidden();
    const saved = await page.evaluate(async () => (await (window as any).__testSettings({ method: "snapshot", args: [] })));
    const entries = dictionary ? saved.dictionaryEntries : saved.snippets;
    expect(entries).toHaveLength(2);
    expect(dictionary ? entries[0].term : entries[0].replacement).toBe("Local unsaved revision");
    expect(entries[0].enabled).toBe(false);
  });
  });
}

async function addLibraryEntry(page: Page, dictionary: boolean, name: string, text = "Original text") {
  await page.getByRole("button", { name: /^Adicionar (termo|snippet)$/ }).click();
  await page.getByRole("textbox", { name: dictionary ? "Novo termo" : "Nova frase de ativação", exact: true }).fill(name);
  if (dictionary) await page.getByRole("textbox", { name: "Novo termo", exact: true }).press("Enter");
  else {
    await page.getByRole("textbox", { name: "Novo texto do snippet", exact: true }).fill(text);
    await page.getByRole("textbox", { name: "Nova frase de ativação", exact: true }).press("Enter");
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByRole("textbox", { name: "Novo texto do snippet", exact: true }).press("ControlOrMeta+Enter");
  }
  await expect(page.getByRole("dialog")).toBeHidden();
}
async function editLibraryEntry(page: Page, dictionary: boolean, text: string) {
  await page.getByRole("button", { name: dictionary ? "Editar termo 1" : "Editar snippet 1", exact: true }).click();
  await page.getByRole("textbox", { name: dictionary ? "Termo 1" : "Texto do snippet 1", exact: true }).fill(text);
  await page.getByRole("button", { name: /^Salvar (termo|snippet)$/ }).click();
  await expect(page.getByRole("dialog")).toBeHidden();
}
