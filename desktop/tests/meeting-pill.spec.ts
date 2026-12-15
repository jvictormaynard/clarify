import { expect, test } from "@playwright/test";

test("the existing dock becomes a compact meeting recorder and returns to idle", async ({ page }) => {
  await page.addInitScript(() => {
    let publish: (message: unknown) => void;
    const state = { surface: "idle", uiLanguage: "pt", language: "pt" };
    const stopRequests: string[] = [];
    const calls: string[] = [];
    Object.assign(window, {
      publishMeeting: (meeting: object) => publish({ event: "meeting-status", state: meeting }),
      publishWorkflow: (patch: object) => publish({ event: "workflow", state: { ...state, ...patch } }),
      stopRequests,
      calls,
      clarifyDesktop: {
        subscribe(listener: typeof publish) { publish = listener; return () => {}; },
        ready: async () => publish({ event: "workflow", state }),
        onWindow(listener: (event: string) => void) {
          window.addEventListener("dock", event => listener((event as CustomEvent).detail));
          return () => {};
        },
        call: async (channel: string, method: string) => { calls.push(`${channel}:${method}`); },
        window: async (method: string, value: string) => {
          if (method === "stopMeeting") stopRequests.push(value);
        },
      },
    });
  });
  const meeting = (state: { status?: string; id?: string; level?: number; duration?: number }) => page.evaluate(value => {
    (window as unknown as { publishMeeting: (state: object) => void }).publishMeeting(value);
  }, state);

  await page.setViewportSize({ width: 320, height: 180 });
  await page.goto("/?surface=pill");
  const dock = page.locator(".workflow-pill");
  await expect(dock).toHaveAttribute("data-collapsed", "true");
  const originalDock = await dock.elementHandle();

  await meeting({ status: "starting", id: "meeting-1" });
  await expect(dock.getByRole("button", { name: "Iniciando reunião" })).toBeVisible();
  await expect(page.locator("[data-pill-interactive]")).toHaveCount(1);

  await meeting({ status: "recording", id: "meeting-1", level: .4, duration: 65 });
  const stop = dock.getByRole("button", { name: "Parar gravação da reunião" });
  await expect(dock.getByRole("button")).toHaveCount(1);
  await expect(dock.getByRole("button", { name: "Reuniões" })).toHaveText("01:05");
  await expect(dock.getByText("Gravando reunião")).toHaveCount(0);
  await expect(dock.locator(".pill-meter")).toBeVisible();
  await expect.poll(() => dock.locator(".pill-meter i").nth(5).evaluate(bar => bar.getBoundingClientRect().height)).toBeGreaterThan(5);
  expect(await originalDock?.evaluate(node => node.isConnected)).toBe(true);
  await dock.getByRole("button", { name: "Reuniões" }).click();
  expect(await page.evaluate(() => (window as unknown as { calls: string[] }).calls)).toEqual(["meetings:open"]);

  await meeting({ status: "paused", id: "meeting-1", duration: 65 });
  await expect(dock.getByRole("button", { name: "Reunião pausada" })).toHaveText("01:05");
  await expect(dock.locator(".pill-meter")).toHaveCount(0);

  await page.emulateMedia({ reducedMotion: "reduce" });
  await meeting({ status: "recording", id: "meeting-1", level: 0, duration: 66 });
  await expect(dock.getByText("01:06")).toBeVisible();
  await dock.getByRole("button", { name: "Reuniões" }).press("Tab");
  await expect(stop).toBeInViewport();
  await expect(stop).toBeFocused();
  await page.keyboard.press("Enter");
  expect(await page.evaluate(() => (window as unknown as { stopRequests: string[] }).stopRequests)).toEqual(["meeting-1"]);

  await meeting({ status: "finalizing", id: "meeting-1" });
  await expect(dock.getByRole("button", { name: "Salvando reunião" })).toBeVisible();
  await expect(stop).toHaveCount(0);
  await meeting({});
  await expect(dock).toHaveAttribute("data-collapsed", "true");
  expect(await originalDock?.evaluate(node => node.isConnected)).toBe(true);

  await meeting({ status: "interrupted" });
  await expect(dock.getByRole("button", { name: "Reunião interrompida" })).toBeInViewport();
  await expect(dock.getByRole("button", { name: "Iniciar gravação" })).toBeEnabled();

  const previousResult = dock.getByText("Resultado anterior");
  await page.evaluate(() => (window as unknown as { publishWorkflow: (state: object) => void })
    .publishWorkflow({ surface: "voice_result", result: "Resultado anterior" }));
  await expect(previousResult).toBeVisible();
  await meeting({ status: "recording", id: "meeting-2", duration: 3601 });
  await expect(previousResult).toHaveCount(0);
  await expect(dock.getByText("1:00:01")).toBeVisible();
  await expect(stop).toHaveCount(0);
  const position = await dock.locator(".pill-frame").boundingBox();
  await page.evaluate(() => window.dispatchEvent(new CustomEvent("dock", { detail: "pointer-enter" })));
  await expect(stop).toBeVisible();
  expect((await dock.locator(".pill-frame").boundingBox())?.x).toBeCloseTo(position!.x);
  await stop.click();
  expect(await page.evaluate(() => (window as unknown as { stopRequests: string[] }).stopRequests)).toEqual(["meeting-1", "meeting-2"]);
  await page.keyboard.press("Escape");
  await meeting({});
  await expect(previousResult).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { calls: string[] }).calls)).toEqual(["meetings:open"]);
});
