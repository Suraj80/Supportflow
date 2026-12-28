import path from "node:path";

import { defineConfig } from "@playwright/test";

const backend = path.resolve(process.cwd(), "../../backend");
const python = path.join(
  backend, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
);
const apiUrl = "http://127.0.0.1:18001";
const webUrl = "http://127.0.0.1:5174";

export default defineConfig({
  testDir: "./e2e",
  use: {
    baseURL: webUrl,
    browserName: "chromium",
    channel: !process.env.CI && process.platform === "win32" ? "chrome" : undefined,
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: `"${python}" -m uvicorn app.main:app --host 127.0.0.1 --port 18001`,
      cwd: backend,
      url: `${apiUrl}/health`,
      env: {
        CHAT_MODEL: "fake",
        CHAT_FAKE_DELAY_MS: "4000",
        CHAT_EMBEDDED_WORKER: "true",
        CHAT_QUEUE: "playwright",
        EMBEDDING_MODEL: "fake",
        KNOWLEDGE_QUEUE: "playwright",
        KNOWLEDGE_EMBEDDED_WORKER: "true",
        BROWSER_ORIGIN: webUrl,
      },
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      command: "npm run dev -- --port 5174 --strictPort",
      url: webUrl,
      env: { VITE_API_TARGET: apiUrl },
      reuseExistingServer: false,
      timeout: 30_000,
    },
  ],
});
