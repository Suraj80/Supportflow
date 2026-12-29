import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import path from "node:path";
import { promisify } from "node:util";

import { expect, test } from "@playwright/test";

const runFile = promisify(execFile);
const backend = path.resolve(process.cwd(), "../../backend");
const python = path.join(
  backend, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
);

test("admin uploads a policy and customer sees a cited answer", async ({ page }) => {
  const email = `knowledge-e2e-${randomUUID().replaceAll("-", "")}@example.com`;
  const password = "a-long-local-test-password";
  try {
    const registered = await page.request.post("/api/v1/auth/register", {
      data: { email, password, organization_name: "Knowledge E2E Store" },
    });
    expect(registered.status()).toBe(201);
    const { organization_id: organizationId } = await registered.json() as { organization_id: string };
    await page.goto("/login");
    await page.getByLabel("Email address").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).last().click();
    await page.getByRole("button", { name: "Knowledge documents" }).click();
    await expect(page.getByRole("heading", { name: "Knowledge documents" })).toBeVisible();
    await page.getByLabel("Policy document").setInputFiles({
      name: "returns.md", mimeType: "text/markdown",
      buffer: Buffer.from("# Returns\nThe violet kettle can be returned within 31 days of delivery."),
    });
    await page.getByRole("button", { name: "Upload document" }).click();
    await expect(page.getByText("ready", { exact: true })).toBeVisible({ timeout: 30_000 });
    await page.goto(`/chat/org-${organizationId.replaceAll("-", "")}`);
    await page.getByLabel("Your message").fill("When can the violet kettle be returned after delivery?");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByText(/31 days/)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(/returns.md/)).toBeVisible();
  } finally {
    await runFile(python, [path.join(backend, "tests/e2e/cleanup_account.py"), email], {
      cwd: backend,
      env: { ...process.env, PYTHONPATH: backend },
    });
  }
});

test.setTimeout(90_000);
