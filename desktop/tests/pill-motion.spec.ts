import { expect, test } from "@playwright/test";

test("the dock follows the painted capsule through a reversal and respects reduced motion", async ({ page }) => {
  await page.addInitScript(() => {
    let dispatch: (event: string) => void;
    let publish: (message: unknown) => void;
    Object.assign(window, {
      dockEvent: (event: string) => dispatch(event),
      clarifyDesktop: {
        subscribe(listener: typeof publish) { publish = listener; return () => {}; },
        ready: async () => publish({ event: "workflow", state: { surface: "idle", uiLanguage: "en" } }),
        onWindow(listener: typeof dispatch) { dispatch = listener; return () => {}; },
        call: async () => null,
        window: async (method: string, regions: DOMRect[]) => {
          if (method === "regions") Object.assign(window, { hitWidth: regions[0].width });
        },
      },
    });
  });
  const send = (event: string) => page.evaluate(event => {
    (window as unknown as { dockEvent: (event: string) => void }).dockEvent(event);
  }, event);
  await page.setViewportSize({ width: 660, height: 272 });
  await page.goto("/?surface=pill");
  const dock = page.locator(".workflow-pill");
  const frame = page.locator("[data-dock-hover-target]");
  await expect(frame).toHaveCSS("width", "48px");
  await page.addStyleTag({ content: ".pill-stage { --duration-tab: 2s; --duration-release: 2s; }" });
  await send("pointer-enter");
  await expect(dock).toHaveAttribute("data-collapsed", "false");
  const middle = await frame.evaluate(async element => {
    const animation = element.getAnimations().find(item => item instanceof CSSTransition && item.transitionProperty === "width");
    if (!animation?.effect) return null;
    animation.pause();
    animation.currentTime = Number(animation.effect.getTiming().duration) / 5;
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    return { width: element.getBoundingClientRect().width, hit: (window as unknown as { hitWidth: number }).hitWidth };
  });
  expect(middle).not.toBeNull();
  expect(middle!.width).toBeGreaterThan(48);
  expect(middle!.width).toBeLessThan(108);
  expect(middle!.hit).toBeCloseTo(middle!.width + 16);
  await send("dock-collapse");
  await expect(dock).toHaveAttribute("data-collapsed", "true");
  await expect(dock.getByRole("button")).toHaveCount(0);
  await expect(frame).toHaveCSS("width", "48px");

  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(page.locator(".pill-stage")).toHaveCSS("transition-property", "none");
  await send("pointer-enter");
  await expect(dock).toHaveAttribute("data-collapsed", "false");
  expect(await frame.evaluate(element => element.getBoundingClientRect().width)).toBe(108);
  expect(await dock.evaluate(element => element.getAnimations({ subtree: true }).length)).toBe(0);
});
