import { expect, test } from "@playwright/test";

// Bars that start between device pixels get soft edges and look different in
// width. The wave snaps every bar to whole device pixels at any screen scale.
for (const scale of [1.25, 2]) {
  test.describe(`at ${scale}x`, () => {
    test.use({ deviceScaleFactor: scale });
    test("every wave bar starts on a whole device pixel and has one width", async ({ page }) => {
      await page.addInitScript(() => {
        let publish: (message: unknown) => void;
        window.clarifyDesktop = {
          subscribe(listener) { publish = listener; return () => {}; },
          ready: async () => {
            publish({ event: "workflow", state: { surface: "idle", uiLanguage: "en", language: "en" } });
            publish({ event: "meeting-status", state: { status: "recording", id: "m1", level: .4 } });
          },
          onWindow: () => () => {},
          call: async () => null,
          window: async () => {},
        } as unknown as typeof window.clarifyDesktop;
      });
      await page.setViewportSize({ width: 660, height: 200 });
      await page.goto("/?surface=pill");
      const bars = page.locator(".pill-meter i");
      await expect(bars).toHaveCount(12);
      await expect.poll(() => bars.evaluateAll(items => items.every(item => {
        const start = item.getBoundingClientRect().x * devicePixelRatio;
        return Math.abs(start - Math.round(start)) < .02;
      }))).toBe(true);
      const widths = await bars.evaluateAll(items => items.map(item => Math.round(item.getBoundingClientRect().width * devicePixelRatio * 10)));
      expect(new Set(widths).size).toBe(1);
    });
  });
}
