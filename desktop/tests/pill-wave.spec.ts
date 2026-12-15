import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    let publish: (message: unknown) => void;
    const level = (value: number) => publish({ event: "meeting-status", state: {
      status: "recording", id: "m1", level: value,
    } });
    Object.assign(window, {
      setLevel: level,
      clarifyDesktop: {
        subscribe(listener: typeof publish) { publish = listener; return () => {}; },
        ready: async () => {
          publish({ event: "workflow", state: { surface: "idle", uiLanguage: "en" } });
          level(.4);
        },
        onWindow: () => () => {},
        call: async () => null,
        window: async () => {},
      },
    });
  });
});

// Bars that start between device pixels get soft edges and look different in
// width. The wave snaps every bar to whole device pixels at any screen scale.
for (const scale of [1.25, 2]) {
  test.describe(`at ${scale}x`, () => {
    test.use({ deviceScaleFactor: scale });
    test("every wave bar starts on a whole device pixel and has one width", async ({ page }) => {
      await page.setViewportSize({ width: 660, height: 200 });
      await page.goto("/?surface=pill");
      const bars = page.locator(".pill-meter i");
      await expect(bars).toHaveCount(8);
      await expect.poll(() => bars.evaluateAll(items => items.every(item => {
        const start = item.getBoundingClientRect().x * devicePixelRatio;
        return Math.abs(start - Math.round(start)) < .02;
      }))).toBe(true);
      const widths = await bars.evaluateAll(items => items.map(item => Math.round(item.getBoundingClientRect().width * devicePixelRatio * 10)));
      expect(new Set(widths).size).toBe(1);
    });
  });
}

test("the meter sleeps at a steady level and wakes for silence and speech", async ({ page }) => {
  await page.clock.install({ time: 0 });
  await page.clock.pauseAt(1000);
  await page.goto("/?surface=pill");
  const bar = page.locator(".pill-meter i").last();
  await expect(bar).toBeAttached();
  await page.clock.runFor(2000);
  const height = () => bar.evaluate(node => node.getBoundingClientRect().height);
  const steady = await height();
  expect(steady).toBeGreaterThan(2);
  const level = (value: number) => page.evaluate(value => {
    (window as unknown as { setLevel: (value: number) => void }).setLevel(value);
  }, value);
  await page.evaluate(() => {
    const next = window.requestAnimationFrame.bind(window);
    let requests = 0;
    window.requestAnimationFrame = callback => { requests++; return next(callback); };
    Object.assign(window, { frameCount: () => requests });
  });
  await level(.401);
  await page.clock.runFor(250);
  expect(await page.evaluate(() => (window as unknown as { frameCount: () => number }).frameCount())).toBe(0);
  await level(0);
  await page.clock.runFor(1600);
  expect(await height()).toBe(2);
  await level(.8);
  await page.clock.runFor(200);
  expect(await height()).toBeGreaterThan(steady);
});
