import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import path from "node:path";
import { promisify } from "node:util";

import { expect, test } from "@playwright/test";

const runFile = promisify(execFile);
const backend = path.resolve(process.cwd(), "../../backend");
const python = path.join(
  backend,
  ".venv",
  process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
);

test("public landing page links to sign in and registration", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Helpful answers from the knowledge you trust." })).toBeVisible();
  await page.getByRole("link", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Sign in to your workspace" })).toBeVisible();
  await page.goto("/");
  await page.getByRole("link", { name: /Create a workspace/ }).click();
  await expect(page).toHaveURL(/\/login\?mode=register$/);
  await expect(page.getByRole("heading", { name: "Create your workspace" })).toBeVisible();
});
test("auth forms fit common desktop and mobile viewports", async ({ browser }) => {
  for (const viewport of [{ width: 1280, height: 720 }, { width: 390, height: 700 }]) {
    const page = await browser.newPage({ viewport });
    try {
      await page.goto("/login");
      await expect(page.getByRole("heading", { name: "Sign in to your workspace" })).toBeVisible();
      for (const mode of ["login", "register"]) {
        if (mode === "register") {
          await page.getByRole("button", { name: "Create workspace", pressed: false }).click();
        }
        const dimensions = await page.evaluate(() => ({
          contentHeight: document.documentElement.scrollHeight,
          viewportHeight: window.innerHeight,
          contentWidth: document.documentElement.scrollWidth,
          viewportWidth: window.innerWidth,
        }));
        expect(dimensions.contentHeight).toBeLessThanOrEqual(dimensions.viewportHeight);
        expect(dimensions.contentWidth).toBeLessThanOrEqual(dimensions.viewportWidth);
      }
    } finally {
      await page.close();
    }
  }
});

test("create a workspace, restore the session, then sign out", async ({ page, context }) => {
  const email = "e2e-" + randomUUID().replaceAll("-", "") + "@example.com";
  const password = "a-long-local-test-password";
  try {
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "Sign in to your workspace" })).toBeVisible();
    await page.getByRole("button", { name: "Create workspace", pressed: false }).click();
    await page.getByLabel("Organization name").fill("North Star Test Store");
    await page.getByLabel("Email address").fill(email);
    await page.getByLabel("Password").fill(password);
    await page
      .getByRole("form", { name: "Account form" })
      .getByRole("button", { name: "Create workspace" })
      .click();
    await expect(page.getByRole("heading", { name: "Welcome to North Star Test Store" })).toBeVisible();
    await expect(page.getByText("Organization admin")).toBeVisible();

    const refreshCookie = (await context.cookies()).find(
      (cookie) => cookie.name === "supportflow_refresh",
    );
    expect(refreshCookie?.httpOnly).toBe(true);
    expect(refreshCookie?.sameSite).toBe("Strict");
    expect(await page.evaluate(() => document.cookie.includes("supportflow_refresh"))).toBe(false);

    await page.reload();
    await expect(page.getByRole("heading", { name: "Welcome to North Star Test Store" })).toBeVisible();
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByRole("heading", { name: "Sign in to your workspace" })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", { name: "Sign in to your workspace" })).toBeVisible();
    await page.getByLabel("Email address").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("form", { name: "Account form" }).getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("heading", { name: "Welcome to North Star Test Store" })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", { name: "Welcome to North Star Test Store" })).toBeVisible();
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByRole("heading", { name: "Sign in to your workspace" })).toBeVisible();
  } finally {
    await runFile(python, [path.join(backend, "tests/e2e/cleanup_account.py"), email], {
      cwd: backend,
      env: { ...process.env, PYTHONPATH: backend },
    });
  }
});
