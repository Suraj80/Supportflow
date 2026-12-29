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

test("customer handoff reaches the staff inbox and closes after a reply", async ({ browser }) => {
  const email = `handoff-e2e-${randomUUID().replaceAll("-", "")}@example.com`;
  const password = "a-long-local-test-password";
  const customer = await browser.newPage();
  const staff = await browser.newPage();
  try {
    const registered = await customer.request.post("/api/v1/auth/register", {
      data: { email, password, organization_name: "Handoff E2E Store" },
    });
    expect(registered.status()).toBe(201);
    const { organization_id: organizationId } = await registered.json() as { organization_id: string };
    await customer.goto(`/chat/org-${organizationId.replaceAll("-", "")}`);
    await expect(customer.getByRole("heading", { name: "Handoff E2E Store" })).toBeVisible({ timeout: 15_000 });
    await customer.getByRole("button", { name: "Talk to a person" }).click();
    await expect(customer.getByText(/A person has been requested/)).toBeVisible();
    await customer.getByLabel("Your message").fill("Please help with my return.");
    await customer.getByRole("button", { name: "Send" }).click();

    await staff.goto("/login");
    await staff.getByLabel("Email address").fill(email);
    await staff.getByLabel("Password").fill(password);
    await staff.getByRole("form", { name: "Account form" })
      .getByRole("button", { name: "Sign in" }).click();
    await staff.getByRole("button", { name: "Inbox", exact: true }).click();
    await expect(staff.getByRole("button", { name: "Claim ticket" })).toBeVisible();
    await staff.getByRole("button", { name: "Claim ticket" }).click();
    await staff.getByLabel("Reply to customer").fill("A team member can help with your return.");
    await staff.getByRole("button", { name: "Send" }).click();
    await expect(customer.getByText("A team member can help with your return.")).toBeVisible({ timeout: 15_000 });
    await staff.getByRole("button", { name: "Resolve" }).click();
    await expect(customer.getByText(/This conversation is resolved/)).toBeVisible({ timeout: 15_000 });
    await customer.getByRole("button", { name: "Start a new chat" }).click();
    await expect(customer.getByRole("button", { name: "Talk to a person" })).toBeVisible();
  } finally {
    await customer.close();
    await staff.close();
    await runFile(python, [path.join(backend, "tests/e2e/cleanup_account.py"), email], {
      cwd: backend, env: { ...process.env, PYTHONPATH: backend },
    });
  }
});

test.setTimeout(90_000);
