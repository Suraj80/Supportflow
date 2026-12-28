import { spawn, execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import path from "node:path";
import { promisify } from "node:util";

import { expect, test } from "@playwright/test";

const runFile = promisify(execFile);
const backend = path.resolve(process.cwd(), "../../backend");
const python = path.join(
  backend, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
);

test("customer chat streams and survives a mobile reload", async ({ page }) => {
  const email = `chat-e2e-${randomUUID().replaceAll("-", "")}@example.com`;
  const worker = spawn(python, ["-m", "app.modules.chat.worker"], {
    cwd: backend,
    env: { ...process.env, CHAT_MODEL: "fake", CHAT_FAKE_DELAY_MS: "4000" },
    stdio: "ignore",
    windowsHide: true,
  });
  try {
    const registered = await page.request.post("/api/v1/auth/register", {
      data: { email, password: "a-long-local-test-password", organization_name: "Chat E2E Store" },
    });
    expect(registered.status()).toBe(201);
    const { organization_id: organizationId } = await registered.json() as { organization_id: string };
    await page.setViewportSize({ width: 390, height: 700 });
    await page.goto(`/chat/org-${organizationId.replaceAll("-", "")}`);
    await expect(page.getByRole("heading", { name: "Chat E2E Store" })).toBeVisible({ timeout: 15_000 });
    await page.getByLabel("Your message").fill("Hello");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByText("I can help with general questions.")).toBeVisible({ timeout: 20_000 });
    const stored = await page.evaluate(() => JSON.parse(
      sessionStorage.getItem(`supportflow-chat:${location.pathname.split("/")[2]}`) || "null",
    )) as { session: { token: string }; conversationId: string };
    const midReply = await page.request.get(
      `/api/v1/chat/conversations/${stored.conversationId}/messages`,
      { headers: { Authorization: `Bearer ${stored.session.token}` } },
    );
    expect((await midReply.json()).active_run_id).toBeTruthy();
    await page.reload();
    await expect(page.getByText(/For store-specific details, please contact the store directly/)).toBeVisible({ timeout: 20_000 });
    await expect(page.getByLabel("Your message")).toBeVisible();
    const dimensions = await page.evaluate(() => ({
      width: document.documentElement.scrollWidth,
      viewportWidth: window.innerWidth,
      height: document.documentElement.scrollHeight,
      viewportHeight: window.innerHeight,
    }));
    expect(dimensions.width).toBeLessThanOrEqual(dimensions.viewportWidth);
    expect(dimensions.height).toBeLessThanOrEqual(dimensions.viewportHeight);
  } finally {
    worker.kill();
    await runFile(python, [path.join(backend, "tests/e2e/cleanup_account.py"), email], {
      cwd: backend,
    });
  }
});

test.setTimeout(45_000);
