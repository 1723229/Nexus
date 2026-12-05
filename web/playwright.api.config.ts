import { defineConfig } from "@playwright/test";
import platform, { reporters } from "./playwright.config";
import { resolve } from "node:path";

export default defineConfig({
  ...platform,
  testDir: "./api-e2e",
  ...(process.env.NEXUS_E2E_REPORT_DIR && {
    outputDir: resolve(process.env.NEXUS_E2E_REPORT_DIR, "api-artifacts"),
  }),
  reporter: reporters("api"),
});
