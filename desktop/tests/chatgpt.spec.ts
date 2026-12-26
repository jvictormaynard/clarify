import { test, expect, type Page } from "@playwright/test";
import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { createInterface } from "node:readline";
import { navigate, openSettings, openReviewSettings, openTranscriptionSettings } from "./settings-navigation";

let child: ChildProcessWithoutNullStreams;
let id = 0;
const pending = new Map<number, (value: unknown) => void>();
type SessionObservation = {
  clientId: string; authorizationClientId: string; accountId: string;
  accountCount: number; refreshPending: boolean; planNoticeSeen: boolean;
};
let sessionObservations: SessionObservation[] = [];
let commands: { method: string; args?: unknown[] }[] = [];

// Keep the real saved-registration and refresh behavior behind offline OAuth seams.
const reconnectFixture = String.raw`
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

fixture = Path(sys.argv[1])
sys.path.insert(0, str(fixture.parent.parent))
from chatgpt_auth import ChatGPTPlanError, ChatGPTPlanSession
from tests.support.secret_store import MemorySecretStore
from tests.support.chatgpt_oauth import Listener, OAuthServer, rsa
from tests.support import chatgpt_settings as test_chatgpt_settings
from tests import web_settings_fixture

with TemporaryDirectory() as directory:
    server = OAuthServer(rsa.generate_private_key(public_exponent=65537, key_size=2048))
    store = MemorySecretStore()

    class SavedSession(ChatGPTPlanSession):
        def __init__(self):
            super().__init__(Path(directory), secret_store=store, http=server,
                clock=lambda: server.now,
                listener_factory=lambda: Listener(server.callback))
            super().sign_in(open_browser=server.browser)
            server.now += 3570
            server.fail_refresh = True
            try:
                self.credential()
            except ChatGPTPlanError as error:
                assert error.code == "refresh_failed"
            else:
                raise AssertionError("Expected an uncertain refresh")
            self.report()

        @property
        def state(self):
            return self.snapshot()

        def sign_in(self, *, open_browser, **kwargs):
            super().sign_in(open_browser=server.browser, **kwargs)
            self.report()

        def report(self):
            saved = json.loads(store.get("chatgpt"))
            record = saved["accounts"][saved["active"]]
            web_settings_fixture.emit_fixture(dict(event="chatgpt_session", state=dict(
                clientId=record["client_id"],
                authorizationClientId=server.query["client_id"][0],
                accountId=saved["active"], accountCount=len(saved["accounts"]),
                refreshPending=bool(record.get("refresh_pending")),
                planNoticeSeen=record.get("plan_notice_seen", False),
            )))

    test_chatgpt_settings.FakeChatGPTSession = SavedSession
    raise SystemExit(web_settings_fixture.main())
`;

const recoveryFixture = String.raw`
import sys
import threading
from pathlib import Path

fixture = Path(sys.argv[1])
sys.path.insert(0, str(fixture.parent.parent))
from chatgpt_auth import ChatGPTPlanError
from tests.support import chatgpt_settings as test_chatgpt_settings
from tests import web_settings_fixture

class RecoverySession(test_chatgpt_settings.FakeChatGPTSession):
    def __init__(self):
        super().__init__()
        super().sign_in(open_browser=lambda _: None)
        self.acknowledge_plan_notice()
        self.wait = threading.Event()
        self.attempts = 0

    def sign_in(self, **kwargs):
        self.attempts += 1
        if self.attempts == 1:
            raise ChatGPTPlanError("Synthetic network failure", code="network")
        super().sign_in(**kwargs)

test_chatgpt_settings.FakeChatGPTSession = RecoverySession
raise SystemExit(web_settings_fixture.main())
`;

test.beforeEach(async ({ page }, info) => {
  const actionTimeout = info.timeout, setupStarted = performance.now();
  info.setTimeout(actionTimeout + 30_000);
  if (!process.env.CLARIFY_TEST_PYTHON || !process.env.CLARIFY_TEST_FIXTURE)
    throw new Error("Set CLARIFY_TEST_PYTHON and CLARIFY_TEST_FIXTURE");
  sessionObservations = [];
  commands = [];
  const fixture = info.title.includes("reauthorizes")
    ? ["-c", reconnectFixture, process.env.CLARIFY_TEST_FIXTURE]
    : info.title.includes("failed reconnection")
    ? ["-c", recoveryFixture, process.env.CLARIFY_TEST_FIXTURE]
    : [process.env.CLARIFY_TEST_FIXTURE];
  child = spawn(process.env.CLARIFY_TEST_PYTHON, ["-u", ...fixture,
    "--chatgpt", ...(info.title.includes("permission") ? ["--chatgpt-no-plan"] : []),
    ...(info.title.includes("cancellation") ? ["--chatgpt-wait"] : []),
  ], { windowsHide: true, env: { ...process.env, CLARIFY_TEST_UI_LANGUAGE: "en" } });
  child.stderr.on("data", data => process.stderr.write(data));
  createInterface({ input: child.stdout }).on("line", line => {
    const reply = JSON.parse(line);
    if (reply.event === "chatgpt_session") {
      sessionObservations.push(reply.state);
      return;
    }
    pending.get(reply.id)?.(reply); pending.delete(reply.id);
  });
  await page.route("**/__test_rpc", async route => {
    const key = ++id;
    commands.push(route.request().postDataJSON());
    const result = new Promise(resolve => pending.set(key, resolve));
    child.stdin.write(JSON.stringify({ id: key, ...route.request().postDataJSON() }) + "\n");
    await route.fulfill({ json: await result });
  });
  await page.addInitScript(() => {
    const listeners = new Set<(message: any) => void>();
    (window as any).__testSettings = async (request: unknown) => {
      const response = await fetch("/__test_rpc", { method: "POST", body: JSON.stringify(request) });
      const reply = await response.json(); if (reply.error) throw reply.error; return reply.result;
    };
    (window as any).clarifyDesktop = {
      call: async (_channel: string, method: string, args: unknown[]) => (window as any).__testSettings({method,args}),
      subscribe: (callback: (message:any) => void) => {listeners.add(callback);return () => listeners.delete(callback);},
      onWindow: () => () => {}, ready: async () => {}, window: async () => {},
    };
    setInterval(() => {if(listeners.size)void (window as any).__testSettings({method:'poll',args:[]}).then((state:any)=>listeners.forEach(callback=>callback({event:'settings',state}))).catch(()=>{});},150);
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "History", exact: true })).toBeVisible({ timeout: 30000 });
  info.setTimeout(actionTimeout + Math.ceil(performance.now() - setupStarted));
});

test.afterEach(async () => {
  child?.stdin.end(JSON.stringify({ method: "quit" }) + "\n");
  pending.clear();
});

async function snapshot(page: Page) {
  return page.evaluate(() => (window as any).__testSettings({ method: "snapshot", args: [] }));
}

async function selectChatGPT(page: Page) {
  await navigate(page, "Models and services");
  await page.getByRole("button", { name: "Cloud services", exact: true }).click();
  await page.getByRole("combobox", { name: "Cloud service", exact: true }).click();
  await page.getByRole("option", { name: "ChatGPT (subscription)", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "API key", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Custom address", exact: true })).toHaveCount(0);
}

test("ChatGPT connects without API keys, refreshes account catalogs and persists notice acknowledgement", async ({ page }, info) => {
  test.setTimeout(60_000);
  await selectChatGPT(page);
  await expect(page.getByText(/Audio transcription is excluded/)).toBeVisible();
  await expect(page.getByRole("button", { name: "ChatGPT account options", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Manage usage in ChatGPT", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Continue with ChatGPT", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "You're using your ChatGPT plan", exact: true })).toContainText("You're using your ChatGPT plan");
  await page.getByRole("dialog", { name: "You're using your ChatGPT plan", exact: true }).getByRole("button", { name: "Got it", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "You're using your ChatGPT plan", exact: true })).toBeHidden();
  await expect(page.getByRole("combobox", { name: "ChatGPT account", exact: true })).toContainText("Personal");
  await expect(page.getByRole("button", { name: "Continue with ChatGPT", exact: true })).toHaveCount(0);
  expect((await snapshot(page)).dirty).toBe(false);
  await expect(page.getByRole("button", { name: "Manage usage in ChatGPT", exact: true })).toBeVisible();
  const menu = page.getByRole("button", { name: "ChatGPT account options", exact: true });
  await expect(menu).toBeEnabled();
  await menu.focus();
  await expect(menu).toBeFocused();
  await menu.press("Enter");
  await expect(page.getByRole("menuitem", { name: "Add ChatGPT account", exact: true })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "Reconnect ChatGPT", exact: true })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "Refresh ChatGPT models", exact: true })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "Sign out of ChatGPT", exact: true })).toBeFocused();
  await expect(page.getByRole("menu").getByRole("separator")).toHaveCount(1);
  await page.screenshot({ path: info.outputPath("chatgpt-account-menu-synthetic.png"), fullPage: true });
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await expect(menu).toBeFocused();
  await page.setViewportSize({ width: 390, height: 844 });
  await menu.click();
  const popup = page.getByRole("menu");
  await expect(popup).toBeVisible();
  const bounds = await popup.boundingBox();
  expect(bounds).not.toBeNull();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
  await page.screenshot({ path: info.outputPath("chatgpt-account-menu-narrow-synthetic.png"), fullPage: true });
  await page.keyboard.press("Escape");
  await page.screenshot({ path: info.outputPath("chatgpt-connected-narrow-synthetic.png"), fullPage: true });
  await page.setViewportSize({ width: 1040, height: 760 });
  await menu.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "Add ChatGPT account", exact: true })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "Reconnect ChatGPT", exact: true })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "Refresh ChatGPT models", exact: true })).toBeFocused();
  const validations = commands.filter(command => command.method === "validateProvider").length;
  await page.keyboard.press("Enter");
  await expect.poll(() => commands.filter(command => command.method === "validateProvider").length).toBe(validations + 1);
  await expect(page.getByRole("menu")).toHaveCount(0);
  await expect(menu).toBeEnabled();
  await openReviewSettings(page, "en");
  await page.getByRole("combobox", { name: "Service", exact: true }).click();
  await page.getByRole("option", { name: "ChatGPT (subscription)", exact: true }).click();
  await page.getByRole("combobox", { name: "Model", exact: true }).click();
  await expect(page.getByRole("option")).toHaveText(["First account model", "Second account model"]);
  await page.getByRole("option", { name: "Second account model", exact: true }).click();
  await expect(page.locator('[data-slot="combobox-popup"]')).toHaveCount(0);
  expect((await snapshot(page)).routeModelId).toBe("personal-a");
  const speed = page.getByRole("combobox", { name: "Model speed", exact: true });
  await expect(speed).toHaveText("Standard");
  await speed.press("Enter");
  await expect(page.getByRole("option")).toHaveText(["Standard", "Fast", "Ultrafast"]);
  await expect(page.getByRole("combobox", { name: "Search model speed", exact: true })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(speed).toBeFocused();
  await speed.click();
  await page.getByRole("option", { name: "Fast", exact: true }).click();
  await expect.poll(async () => (await snapshot(page)).routeServiceTier).toBe("priority");
  for (const width of [640, 820, 1040]) {
    await page.setViewportSize({ width, height: 760 });
    await speed.scrollIntoViewIfNeeded();
    await expect(speed).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    await page.screenshot({ path: info.outputPath(`chatgpt-speed-${width}.png`), fullPage: true });
  }
  await expect(page.getByRole("button", { name: "Custom model and address", exact: true })).toHaveCount(0);
  await page.screenshot({ path: info.outputPath("chatgpt-text-synthetic.png"), fullPage: true });
  const modelSettings = await openSettings(page, "Models and services");
  await modelSettings.getByRole("button", { name: "Meeting assistant", exact: true }).click();
  await modelSettings.getByRole("combobox", { name: "Assistant model", exact: true }).click();
  await page.getByRole("option", { name: "Choose another model", exact: true }).click();
  await modelSettings.getByRole("combobox", { name: "Service", exact: true }).click();
  await page.getByRole("option", { name: "ChatGPT (subscription)", exact: true }).click();
  await modelSettings.getByRole("combobox", { name: "Model", exact: true }).click();
  await page.getByRole("option", { name: "Second account model", exact: true }).click();
  await speed.click();
  await page.getByRole("option", { name: "Ultrafast", exact: true }).click();
  await expect.poll(async () => (await snapshot(page)).routeServiceTier).toBe("ultrafast");
  await page.screenshot({ path: info.outputPath("chatgpt-meeting-speed.png"), fullPage: true });
  await openReviewSettings(page, "en");
  await expect(speed).toHaveText("Fast");
  await navigate(page, "Models and services");
  await page.getByRole("button", { name: "Cloud services", exact: true }).click();
  await menu.click();
  await page.getByRole("menuitem", { name: "Add ChatGPT account", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "ChatGPT account", exact: true })).toContainText("Second");
  await page.getByRole("combobox", { name: "ChatGPT account", exact: true }).click();
  await page.getByRole("option", { name: "demo@example.test · Personal", exact: true }).click();
  await expect(page.locator('[data-slot="combobox-popup"]')).toHaveCount(0);
  await expect(page.getByRole("combobox", { name: "ChatGPT account", exact: true })).toContainText("Personal");
  expect((await snapshot(page)).chatgptState.planNoticeSeen).toBe(true);
  await page.getByRole("button", { name: "Manage usage in ChatGPT", exact: true }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath("chatgpt-models-synthetic.png"), fullPage: true });
  await openReviewSettings(page, "en");
  await expect(page.getByRole("combobox", { name: "Model", exact: true })).toContainText("Select");
  await page.getByRole("combobox", { name: "Model", exact: true }).click();
  await page.getByRole("option", { name: "First account model", exact: true }).click();
  expect((await snapshot(page)).routeModelId).toBe("personal-z");
  await expect(speed).toHaveCount(0);
  await navigate(page, "Models and services");
  await page.getByRole("button", { name: "Cloud services", exact: true }).click();
  await menu.click();
  await page.getByRole("menuitem", { name: "Sign out of ChatGPT", exact: true }).click();
  await expect(page.getByText("ChatGPT not connected", { exact: true })).toBeVisible();
  await openReviewSettings(page, "en");
  expect((await snapshot(page)).routeModelOptions).toEqual([]);
  expect((await snapshot(page)).routeModelId).toBe("");
  await openTranscriptionSettings(page, "en");
  await page.getByRole("combobox", { name: "Service", exact: true }).click();
  await expect(page.getByRole("option", { name: "ChatGPT (subscription)", exact: true })).toHaveCount(0);
});

test("ChatGPT reauthorizes a connected saved account with the same client after an uncertain refresh", async ({ page }, info) => {
  expect(sessionObservations).toHaveLength(1);
  const saved = sessionObservations[0];
  expect(saved).toMatchObject({
    clientId: "oaiapp_first", authorizationClientId: "dynamic_agent_client",
    accountCount: 1, refreshPending: true, planNoticeSeen: false,
  });
  await selectChatGPT(page);
  const notice = page.getByRole("dialog", { name: "You're using your ChatGPT plan", exact: true });
  await expect(notice).toBeVisible();
  await notice.getByRole("button", { name: "Got it", exact: true }).click();
  await expect(notice).toBeHidden();
  const before = (await snapshot(page)).chatgptState;
  expect(before).toMatchObject({ connected: true, planEnabled: true, planNoticeSeen: true, accountId: saved.accountId });
  await expect(page.getByRole("combobox", { name: "ChatGPT account", exact: true })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Continue with ChatGPT", exact: true })).toHaveCount(0);
  const menu = page.getByRole("button", { name: "ChatGPT account options", exact: true });
  await expect(page.getByRole("button", { name: "Manage usage in ChatGPT", exact: true })).toBeEnabled();
  await menu.click();
  for (const name of ["Add ChatGPT account", "Sign out of ChatGPT", "Refresh ChatGPT models"])
    await expect(page.getByRole("menuitem", { name, exact: true })).toBeEnabled();
  const reconnect = page.getByRole("menuitem", { name: "Reconnect ChatGPT", exact: true });
  await expect(reconnect).toBeEnabled();
  await reconnect.click();
  await expect.poll(() => sessionObservations.length).toBe(2);
  expect(sessionObservations[1]).toEqual({
    clientId: saved.clientId, authorizationClientId: saved.clientId, accountId: saved.accountId,
    accountCount: 1, refreshPending: false, planNoticeSeen: true,
  });
  // The session reports saved credentials before the controller finishes its command.
  await expect.poll(async () => (await snapshot(page)).chatgptState).toMatchObject({
    connected: true, planEnabled: true, busy: false, accountId: before.accountId,
    accounts: before.accounts, planNoticeSeen: true,
  });
  await expect(menu).toBeEnabled();
  await expect(notice).toBeHidden();
  await page.screenshot({ path: info.outputPath("chatgpt-reconnect-synthetic.png"), fullPage: true });
});

test("ChatGPT identity without plan permission does not enable text models", async ({ page }) => {
  await selectChatGPT(page);
  await expect(page.getByText("Account connected. ChatGPT plan use is not allowed.", { exact: true })).toBeVisible();
  await expect(page.getByRole("dialog", { name: "You're using your ChatGPT plan", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Reconnect ChatGPT", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "ChatGPT account options", exact: true }).click();
  await expect(page.getByRole("menuitem", { name: "Reconnect ChatGPT", exact: true })).toBeEnabled();
  await expect(page.getByRole("menuitem", { name: "Refresh ChatGPT models", exact: true })).toHaveCount(0);
  await page.keyboard.press("Escape");
  expect((await snapshot(page)).chatgptState.planEnabled).toBe(false);
  await openReviewSettings(page, "en");
  await page.getByRole("combobox", { name: "Service", exact: true }).click();
  await page.getByRole("option", { name: "ChatGPT (subscription)", exact: true }).click();
  expect((await snapshot(page)).routeModelStatus).toBe("not_configured");
});

test("ChatGPT sign-in cancellation leaves the account disconnected", async ({ page }) => {
  await selectChatGPT(page);
  await page.getByRole("button", { name: "Continue with ChatGPT", exact: true }).click();
  await expect(page.getByRole("button", { name: "Continue with ChatGPT", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "ChatGPT account options", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(page.getByRole("button", { name: "Continue with ChatGPT", exact: true })).toBeVisible();
  expect((await snapshot(page)).chatgptState.connected).toBe(false);
});

test("ChatGPT failed reconnection and cancellation preserve the saved account", async ({ page }, info) => {
  await selectChatGPT(page);
  const before = (await snapshot(page)).chatgptState;
  await page.getByRole("button", { name: "ChatGPT account options", exact: true }).click();
  await page.getByRole("menuitem", { name: "Reconnect ChatGPT", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText("Could not connect to ChatGPT. Check your connection and try again.");
  const reconnect = page.getByRole("button", { name: "Reconnect ChatGPT", exact: true });
  await expect(reconnect).toBeEnabled();
  await expect(page.getByRole("button", { name: "Continue with ChatGPT", exact: true })).toHaveCount(0);
  await page.screenshot({ path: info.outputPath("chatgpt-reconnect-error-synthetic.png"), fullPage: true });
  await reconnect.click();
  await expect(page.getByRole("button", { name: "Cancel", exact: true })).toBeEnabled();
  await expect(page.getByRole("combobox", { name: "ChatGPT account", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "ChatGPT account options", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(page.getByRole("button", { name: "Cancel", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "ChatGPT account options", exact: true })).toBeEnabled();
  await expect(page.getByRole("combobox", { name: "ChatGPT account", exact: true })).toBeEnabled();
  expect((await snapshot(page)).chatgptState).toMatchObject({
    connected: true, planEnabled: true, busy: false,
    accountId: before.accountId, accounts: before.accounts, planNoticeSeen: true,
  });
});

test("ChatGPT profile models stay available without changing the review draft", async ({ page }, info) => {
  await selectChatGPT(page);
  await page.getByRole("button", { name: "Continue with ChatGPT", exact: true }).click();
  await page.getByRole("dialog", { name: "You're using your ChatGPT plan", exact: true }).getByRole("button", { name: "Got it", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "You're using your ChatGPT plan", exact: true })).toBeHidden();
  await expect(page.getByRole("dialog", { name: "Settings", exact: true })).toBeVisible();
  await openReviewSettings(page, "en");
  const prompt = page.getByRole("textbox", { name: "Instructions", exact: true });
  await prompt.fill("Keep this review draft.");
  const settings = await openSettings(page, "Models and services");
  await settings.getByRole("button", { name: "Action models", exact: true }).click();
  await settings.getByRole("button", { name: "Edit Rewriting profile", exact: true }).click();
  const editor = page.getByRole("dialog", { name: "Processing profile", exact: true });
  await editor.getByRole("combobox", { name: "Profile service", exact: true }).click();
  await page.getByRole("option", { name: "ChatGPT (subscription)", exact: true }).click();
  await editor.getByRole("combobox", { name: "Profile model", exact: true }).click();
  await expect(page.getByRole("option", { name: "First account model", exact: true })).toBeVisible();
  await expect(page.getByRole("option", { name: "Second account model", exact: true })).toBeVisible();
  await page.getByRole("option", { name: "Second account model", exact: true }).click();
  await editor.getByRole("combobox", { name: "Model speed", exact: true }).click();
  await page.getByRole("option", { name: "Ultrafast", exact: true }).click();
  await page.screenshot({ path: info.outputPath("chatgpt-profile-catalog.png") });
  await editor.getByRole("button", { name: "Save profile", exact: true }).click();
  await expect(editor).toBeHidden();
  const saved = await snapshot(page);
  expect(saved.selectedScope).toBe("refinement");
  expect(saved.routePrompt).not.toBe("Keep this review draft.");
  expect(saved.textActionProfiles.find(profile => profile.id === "legacy-rewrite")).toMatchObject({
    modelId: "personal-a", serviceTier: "ultrafast",
  });
  await openReviewSettings(page, "en");
  await expect(prompt).toHaveValue("Keep this review draft.");
});
