import { defineConfig } from "@playwright/test";

const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
const baseURL = "http://127.0.0.1:4181";

export default defineConfig({
  testDir: "./e2e",
  use: {
    baseURL,
    launchOptions: executablePath ? { executablePath } : undefined,
    trace: "retain-on-failure",
  },
  webServer: {
    command: "npm run build && node node_modules/vite/bin/vite.js preview --bypass-lock --host 127.0.0.1 --port 4181 --strictPort",
    url: baseURL,
    reuseExistingServer: false,
  },
});
