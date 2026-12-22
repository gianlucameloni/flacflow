import { defineConfig, devices } from "@playwright/test";

// The app has one workspace and process-wide job slots: the tests run serially against one backend that the
// global setup starts on a temp folder (never the user's dev/ state).
export default defineConfig({
  snapshotDir: process.env.FLACFLOW_UI_REFERENCES,
  testDir: import.meta.dirname,
  testMatch: "*.spec.ts",
  outputDir: "../test-results",
  globalSetup: "./global-setup.ts",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [["list"], ["html", { open: "never", outputFolder: "../playwright-report" }]] : [["list"]],
  use: {
    locale: "it-IT",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
    // the browser pane of Chromium in a container needs this when running as root; harmless otherwise
    launchOptions: { args: process.env.CI ? ["--no-sandbox"] : [] },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], locale: "it-IT" } }],
});
