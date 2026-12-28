export type Organization = {
  id: string;
  name: string;
  role: "org_admin" | "reviewer";
  public_chat_slug: string;
};

type AccessToken = { access_token: string; token_type: "bearer" };

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    credentials: "same-origin",
    ...options,
    headers: { "Content-Type": "application/json", ...options.headers },
  });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const message = typeof payload?.detail === "string" ? payload.detail : "Request failed";
    throw new ApiError(response.status, message);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export function registerWorkspace(input: {
  email: string;
  password: string;
  organization_name: string;
}): Promise<{ user_id: string; organization_id: string }> {
  return request("/auth/register", { method: "POST", body: JSON.stringify(input) });
}

export function browserLogin(email: string, password: string): Promise<AccessToken> {
  return request("/auth/browser/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

let refreshInFlight: Promise<AccessToken> | null = null;

export function browserRefresh(): Promise<AccessToken> {
  if (!refreshInFlight) {
    refreshInFlight = request<AccessToken>("/auth/browser/refresh", { method: "POST" }).finally(
      () => {
        refreshInFlight = null;
      },
    );
  }
  return refreshInFlight;
}

export function browserLogout(): Promise<void> {
  return request("/auth/browser/logout", { method: "POST" });
}

export function getOrganization(accessToken: string): Promise<Organization> {
  return request("/organizations/me", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}
