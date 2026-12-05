import { defineConfig, devices } from "@playwright/test";
import type { ReporterDescription } from "@playwright/test";
import { resolve } from "node:path";

export function reporters(
  suite: "platform" | "catalog" | "api",
): ReporterDescription[] {
  const dir = process.env.NEXUS_E2E_REPORT_DIR;
  return dir
    ? [["list"], ["json", { outputFile: resolve(dir, `${suite}.json`) }]]
    : [["list"]];
}

/** The browser runs against a real Nexus stack; WEB_BASE_URL is where its web client is served. */
export default defineConfig({
  testDir: "./e2e",
  ...(process.env.NEXUS_E2E_REPORT_DIR && {
    outputDir: resolve(process.env.NEXUS_E2E_REPORT_DIR, "platform-artifacts"),
  }),
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: reporters("platform"),
  timeout: 300_000,
  use: {
    baseURL: process.env.WEB_BASE_URL,
    actionTimeout: 15_000,
    navigationTimeout: 60_000,
    // The headless shell cannot record audio with MediaRecorder on Windows.
    channel: process.env.PLAYWRIGHT_CHANNEL ?? "chromium",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
