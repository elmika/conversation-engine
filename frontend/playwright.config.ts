import { defineConfig, devices } from "@playwright/test";

// Run with `make e2e` from the repo root: the specs need the stack in docker-compose.e2e.yml.
export default defineConfig({
  testDir: "./e2e",
  outputDir: "./e2e-output/results",
  reporter: [["list"], ["html", { outputFolder: "./e2e-output/report", open: "never" }]],
  timeout: 60_000,
  forbidOnly: true,
  // A spec that only passes on a second try is a bug to find, not to hide.
  retries: 0,
  // SQLite's write lock is held during some LLM calls (#62), so specs must not compete for it.
  workers: 1,
  use: {
    baseURL: "http://localhost:3000",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "desktop", use: devices["Desktop Chrome"] },
    // Pixel, not iPhone: the iPhone descriptors run on WebKit.
    { name: "phone", use: devices["Pixel 7"] },
  ],
});
