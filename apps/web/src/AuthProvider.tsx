import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import {
  ApiError,
  browserLogin,
  browserLogout,
  browserRefresh,
  getOrganization,
  registerWorkspace,
} from "./authApi";
import type { Organization } from "./authApi";

type AuthState =
  | { status: "checking" }
  | { status: "signed_out"; message?: string }
  | { status: "signed_in"; organization: Organization }
  | { status: "access_denied" };

type AuthActions = {
  state: AuthState;
  signIn: (email: string, password: string) => Promise<void>;
  registerAndSignIn: (organizationName: string, email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  authFetch: (path: string, options?: RequestInit) => Promise<Response>;
};

const AuthContext = createContext<AuthActions | null>(null);
const organizationQueryKey = ["organization", "me"];

class MembershipDeniedError extends Error {}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const accessToken = useRef<string | null>(null);
  const bootPromise = useRef<Promise<Organization> | null>(null);
  const [state, setState] = useState<AuthState>({ status: "checking" });

  function clearSession(message?: string) {
    accessToken.current = null;
    queryClient.removeQueries({ queryKey: organizationQueryKey });
    setState({ status: "signed_out", message });
  }

  async function loadOrganization(token: string): Promise<Organization> {
    async function fetchOrganization(accessToken: string): Promise<Organization> {
      try {
        return await getOrganization(accessToken);
      } catch (error) {
        if (error instanceof ApiError && error.status === 403) {
          throw new MembershipDeniedError();
        }
        throw error;
      }
    }

    queryClient.removeQueries({ queryKey: organizationQueryKey });
    return queryClient.fetchQuery({
      queryKey: organizationQueryKey,
      queryFn: async () => {
        try {
          return await fetchOrganization(token);
        } catch (error) {
          if (!(error instanceof ApiError) || error.status !== 401) throw error;
          const refreshed = await browserRefresh();
          accessToken.current = refreshed.access_token;
          return fetchOrganization(refreshed.access_token);
        }
      },
      retry: false,
    });
  }

  useEffect(() => {
    let cancelled = false;
    if (!bootPromise.current) {
      bootPromise.current = (async () => {
        const refreshed = await browserRefresh();
        accessToken.current = refreshed.access_token;
        return loadOrganization(refreshed.access_token);
      })();
    }
    void bootPromise.current
      .then((organization) => {
        if (!cancelled) setState({ status: "signed_in", organization });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        if (error instanceof MembershipDeniedError) {
          setState({ status: "access_denied" });
        } else if (error instanceof ApiError && error.status === 401) {
          clearSession();
        } else if (error instanceof ApiError && error.status === 403) {
          clearSession("This page address is not allowed for sign-in. Use the configured app URL.");
        } else {
          clearSession("Unable to reach the API. Check that the backend is running.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [queryClient]);

  async function signIn(email: string, password: string) {
    const tokens = await browserLogin(email, password);
    accessToken.current = tokens.access_token;
    try {
      const organization = await loadOrganization(tokens.access_token);
      setState({ status: "signed_in", organization });
    } catch (error) {
      if (error instanceof MembershipDeniedError) {
        setState({ status: "access_denied" });
        return;
      }
      if (error instanceof ApiError && error.status === 401) clearSession();
      throw error;
    }
  }

  async function registerAndSignIn(organizationName: string, email: string, password: string) {
    await registerWorkspace({ organization_name: organizationName, email, password });
    try {
      await signIn(email, password);
    } catch {
      throw new Error("Workspace created. Sign in with your new account to continue.");
    }
  }

  async function signOut() {
    await browserLogout();
    clearSession();
  }

  const authFetch = useCallback(async (path: string, options: RequestInit = {}): Promise<Response> => {
    async function send(token: string) {
      const headers = new Headers(options.headers);
      headers.set("Authorization", `Bearer ${token}`);
      return fetch(`/api/v1${path}`, {
        ...options,
        headers,
      });
    }
    let token = accessToken.current;
    if (!token) {
      const refreshed = await browserRefresh();
      token = refreshed.access_token;
      accessToken.current = token;
    }
    let response = await send(token);
    if (response.status === 401) {
      const refreshed = await browserRefresh();
      accessToken.current = refreshed.access_token;
      response = await send(refreshed.access_token);
    }
    return response;
  }, []);

  return (
    <AuthContext.Provider value={{ state, signIn, registerAndSignIn, signOut, authFetch }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthActions {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
