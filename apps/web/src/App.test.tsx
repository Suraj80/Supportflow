import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import App from "./App";
import { browserRefresh } from "./authApi";
import { AuthProvider } from "./AuthProvider";

const organization = { id: "org-1", name: "North Star Store", role: "org_admin" };
const tokens = { access_token: "access-token", token_type: "bearer" };

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mockFetch(
  handler: (path: string, options?: RequestInit) => Promise<Response> | Response,
) {
  const fetchMock = vi.fn((path: string, options?: RequestInit) => handler(path, options));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderApp() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { ...view, queryClient };
}

function signedOutFetch(path: string): Response {
  if (path.endsWith("/auth/browser/refresh")) return json(401, { detail: "No session" });
  throw new Error("Unexpected request: " + path);
}

describe("workspace identity UI", () => {
  it("shows inline validation before registering", async () => {
    mockFetch(signedOutFetch);
    const user = userEvent.setup();
    renderApp();
    await screen.findByRole("heading", { name: "Sign in to your workspace" });
    await user.click(screen.getByRole("button", { name: "Create workspace", pressed: false }));
    await user.click(within(screen.getByRole("form", { name: "Account form" })).getByRole("button", { name: "Create workspace" }));
    expect(screen.getByText("Enter your organization name.")).toBeInTheDocument();
    expect(screen.getByText("Enter your email address.")).toBeInTheDocument();
    expect(screen.getByText("Enter your password.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Organization name"), "North Star Store");
    await user.type(screen.getByLabelText("Email address"), "admin@example.com");
    await user.type(screen.getByLabelText("Password"), "short");
    await user.click(within(screen.getByRole("form", { name: "Account form" })).getByRole("button", { name: "Create workspace" }));
    expect(screen.getByText("Use at least 12 characters.")).toBeInTheDocument();
  });

  it("registers, signs in, and shows the protected workspace", async () => {
    const fetchMock = mockFetch((path) => {
      if (path.endsWith("/auth/browser/refresh")) return json(401, {});
      if (path.endsWith("/auth/register")) return json(201, { user_id: "user-1", organization_id: "org-1" });
      if (path.endsWith("/auth/browser/login")) return json(200, tokens);
      if (path.endsWith("/organizations/me")) return json(200, organization);
      throw new Error("Unexpected request: " + path);
    });
    const user = userEvent.setup();
    renderApp();
    await screen.findByRole("heading", { name: "Sign in to your workspace" });
    await user.click(screen.getByRole("button", { name: "Create workspace", pressed: false }));
    await user.type(screen.getByLabelText("Organization name"), "North Star Store");
    await user.type(screen.getByLabelText("Email address"), "admin@example.com");
    await user.type(screen.getByLabelText("Password"), "long-enough-password");
    await user.click(within(screen.getByRole("form", { name: "Account form" })).getByRole("button", { name: "Create workspace" }));
    expect(await screen.findByRole("heading", { name: "Welcome to North Star Store" })).toBeInTheDocument();
    expect(screen.getByText("Organization admin")).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([path]) => path.endsWith("/auth/register"))).toBe(true);
  });

  it("reports wrong credentials and duplicate email", async () => {
    mockFetch((path) => {
      if (path.endsWith("/auth/browser/refresh")) return json(401, {});
      if (path.endsWith("/auth/browser/login")) return json(401, { detail: "Invalid credentials" });
      if (path.endsWith("/auth/register")) return json(409, { detail: "Account already exists" });
      throw new Error("Unexpected request: " + path);
    });
    const user = userEvent.setup();
    renderApp();
    await screen.findByRole("heading", { name: "Sign in to your workspace" });
    await user.type(screen.getByLabelText("Email address"), "admin@example.com");
    await user.type(screen.getByLabelText("Password"), "wrong-password");
    await user.click(within(screen.getByRole("form", { name: "Account form" })).getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect.");
    await user.click(screen.getByRole("button", { name: "Create workspace", pressed: false }));
    await user.type(screen.getByLabelText("Organization name"), "Duplicate");
    await user.type(screen.getByLabelText("Password"), "long-enough-password");
    await user.click(within(screen.getByRole("form", { name: "Account form" })).getByRole("button", { name: "Create workspace" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("An account with this email already exists.");
  });

  it("restores a session after remounting and clears organization data on logout", async () => {
    const fetchMock = mockFetch((path) => {
      if (path.endsWith("/auth/browser/refresh")) return json(200, tokens);
      if (path.endsWith("/organizations/me")) return json(200, organization);
      if (path.endsWith("/auth/browser/logout")) return new Response(null, { status: 204 });
      throw new Error("Unexpected request: " + path);
    });
    const first = renderApp();
    await screen.findByRole("heading", { name: "Welcome to North Star Store" });
    first.unmount();
    const second = renderApp();
    await screen.findByRole("heading", { name: "Welcome to North Star Store" });
    expect(fetchMock.mock.calls.filter(([path]) => path.endsWith("/auth/browser/refresh"))).toHaveLength(2);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Sign in to your workspace" })).toBeInTheDocument();
    expect(second.queryClient.getQueryData(["organization", "me"])).toBeUndefined();
  });

  it("lets a user sign out when membership is removed", async () => {
    mockFetch((path) => {
      if (path.endsWith("/auth/browser/refresh")) return json(200, tokens);
      if (path.endsWith("/organizations/me")) return json(403, { detail: "Membership required" });
      if (path.endsWith("/auth/browser/logout")) return new Response(null, { status: 204 });
      throw new Error("Unexpected request: " + path);
    });
    renderApp();
    expect(await screen.findByRole("heading", { name: "Workspace access unavailable" })).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Sign in to your workspace" })).toBeInTheDocument();
  });

  it("does not confuse an origin rejection with missing membership", async () => {
    mockFetch((path) => {
      if (path.endsWith("/auth/browser/refresh")) {
        return json(403, { detail: "Browser origin not allowed" });
      }
      throw new Error("Unexpected request: " + path);
    });
    renderApp();
    expect(await screen.findByRole("heading", { name: "Sign in to your workspace" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("This page address is not allowed");
    expect(screen.queryByRole("heading", { name: "Workspace access unavailable" })).not.toBeInTheDocument();
  });

  it("refreshes and retries once when organization lookup returns 401", async () => {
    let refreshCount = 0;
    let organizationCount = 0;
    mockFetch((path) => {
      if (path.endsWith("/auth/browser/refresh")) {
        refreshCount += 1;
        return json(200, tokens);
      }
      if (path.endsWith("/organizations/me")) {
        organizationCount += 1;
        return organizationCount === 1 ? json(401, {}) : json(200, organization);
      }
      throw new Error("Unexpected request: " + path);
    });
    renderApp();
    expect(await screen.findByRole("heading", { name: "Welcome to North Star Store" })).toBeInTheDocument();
    expect(refreshCount).toBe(2);
    expect(organizationCount).toBe(2);
  });

  it("disables duplicate sign-in while the request is pending", async () => {
    let resolveLogin!: (response: Response) => void;
    mockFetch((path) => {
      if (path.endsWith("/auth/browser/refresh")) return json(401, {});
      if (path.endsWith("/auth/browser/login")) {
        return new Promise<Response>((done) => { resolveLogin = done; });
      }
      if (path.endsWith("/organizations/me")) return json(200, organization);
      throw new Error("Unexpected request: " + path);
    });
    const user = userEvent.setup();
    renderApp();
    await screen.findByRole("heading", { name: "Sign in to your workspace" });
    await user.type(screen.getByLabelText("Email address"), "admin@example.com");
    await user.type(screen.getByLabelText("Password"), "long-enough-password");
    await user.click(within(screen.getByRole("form", { name: "Account form" })).getByRole("button", { name: "Sign in" }));
    expect(screen.getByRole("button", { name: "Please wait…" })).toBeDisabled();
    resolveLogin(json(200, tokens));
    expect(await screen.findByRole("heading", { name: "Welcome to North Star Store" })).toBeInTheDocument();
  });

  it("shares one in-flight refresh request", async () => {
    let resolve!: (response: Response) => void;
    const fetchMock = mockFetch(() => new Promise<Response>((done) => { resolve = done; }));
    const first = browserRefresh();
    const second = browserRefresh();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    resolve(json(200, tokens));
    expect(await first).toEqual(tokens);
    expect(await second).toEqual(tokens);
  });
});
