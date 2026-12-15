import { defineConfig, devices } from "@playwright/test";
import { browserChannel } from "./scripts/test-environment.mjs";
const port = Number(process.env.CLARIFY_TEST_PORT ?? 1420);
if (!Number.isInteger(port) || port < 1 || port > 65535) {
  throw new Error("CLARIFY_TEST_PORT must be a TCP port from 1 to 65535.");
}
const bundle = "node_modules/.cache/settings-browser";
const baseURL = `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "./tests", timeout: 30000,
  // Each test owns its Python controller and page, so tests can share the machine.
  // Hosted Windows runners have 4 cores. With 4 workers there, one Python
  // controller and one browser per core starved the tests, and timing-dependent
  // steps failed. Windows uses half the cores.
  fullyParallel: true,
  workers: process.env.CI ? (process.platform === "win32" ? "50%" : "100%") : undefined,
  // Unit contracts live in unit-tests/ and use bunfig.toml.
  testMatch: "**/*.spec.ts",
  outputDir: "./test-results/browser",
  use: {
    locale: "pt-BR", baseURL, channel: browserChannel(), headless: true,
    viewport: { width: 1040, height: 760 },
    // The default fixture uses Windows shortcuts. Mac scenarios opt in explicitly.
    userAgent: devices["Desktop Chrome"].userAgent,
  },
  // The Vite dev server sends one request for each source module, which starves
  // parallel pages. Bundle once, but keep the React development warnings.
  webServer: {
    command: `node node_modules/vite/bin/vite.js build --mode development --minify false --outDir ${bundle} --emptyOutDir && node scripts/serve-built.mjs ${bundle}`,
    env: { NODE_ENV: "development", CLARIFY_TEST_PORT: String(port) },
    url: baseURL, reuseExistingServer: false,
  },
});
