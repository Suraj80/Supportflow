import { useState } from "react";
import type { FormEvent } from "react";

import { ApiError } from "./authApi";
import { useAuth } from "./AuthProvider";
import DocumentsPanel from "./DocumentsPanel";

type Mode = "login" | "register";
type FormErrors = Partial<Record<"email" | "password" | "organization", string>>;

function Brand() {
  return (
    <div className="flex items-center gap-3" aria-label="SupportFlow">
      <span className="flex size-10 items-center justify-center rounded-xl bg-teal-800 text-lg font-bold text-white">S</span>
      <span className="text-lg font-semibold tracking-tight text-slate-900">SupportFlow</span>
    </div>
  );
}

function AuthForm() {
  const { state, signIn, registerAndSignIn } = useAuth();
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [organizationName, setOrganizationName] = useState("");
  const [errors, setErrors] = useState<FormErrors>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  function changeMode(next: Mode) {
    setMode(next);
    setPassword("");
    setErrors({});
    setServerError(null);
  }

  function validate(): FormErrors {
    const next: FormErrors = {};
    if (!email.trim()) next.email = "Enter your email address.";
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      next.email = "Enter a valid email address.";
    }
    if (!password) next.password = "Enter your password.";
    else if (mode === "register" && password.length < 12) {
      next.password = "Use at least 12 characters.";
    }
    if (mode === "register" && !organizationName.trim()) {
      next.organization = "Enter your organization name.";
    }
    return next;
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const next = validate();
    setErrors(next);
    setServerError(null);
    if (Object.keys(next).length) return;
    setPending(true);
    try {
      if (mode === "register") {
        await registerAndSignIn(organizationName.trim(), email.trim(), password);
      } else {
        await signIn(email.trim(), password);
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setServerError("Email or password is incorrect.");
      } else if (error instanceof ApiError && error.status === 409) {
        setServerError("An account with this email already exists. Sign in instead.");
      } else if (error instanceof ApiError && error.status === 403) {
        setServerError(
          error.message === "Browser origin not allowed"
            ? "This page address is not allowed for sign-in. Use the configured app URL."
            : "Your account does not have an active organization membership.",
        );
      } else if (error instanceof ApiError && error.status === 422) {
        setServerError("Check your details and try again.");
      } else if (error instanceof Error && error.message.startsWith("Workspace created.")) {
        setServerError(error.message);
        setMode("login");
      } else {
        setServerError("Could not connect to the API. Check that the backend is running.");
      }
    } finally {
      setPending(false);
    }
  }

  const tabClass = (active: boolean) =>
    "flex-1 rounded-lg px-4 py-2.5 text-sm font-semibold transition " +
    (active ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-800");

  return (
    <div className="auth-backdrop flex min-h-dvh flex-col">
      <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-6 py-3 sm:px-10 sm:py-4">
        <Brand />
        <span className="hidden rounded-full border border-teal-800/15 bg-white/70 px-4 py-2 text-xs font-semibold uppercase tracking-[0.16em] text-teal-900 sm:block">Merchant workspace</span>
      </header>

      <main className="mx-auto grid w-full max-w-6xl flex-1 items-center gap-8 px-6 py-3 sm:px-10 sm:py-5 lg:grid-cols-[1fr_440px] lg:gap-16">
        <section className="hidden max-w-xl lg:block">
          <p className="mb-4 inline-flex rounded-full border border-teal-700/20 bg-teal-50 px-4 py-2 text-xs font-bold uppercase tracking-[0.18em] text-teal-800">
            Support, with a human in control
          </p>
          <h1 className="text-4xl font-semibold leading-[1.12] tracking-[-0.045em] text-slate-950 lg:text-5xl">
            A calmer place to run customer support.
          </h1>
          <p className="mt-4 max-w-lg text-base leading-7 text-slate-600">
            Create your workspace and bring your team into one place. Knowledge, conversations,
            and approvals are the next steps for SupportFlow.
          </p>
          <div className="mt-7 flex items-center gap-4 border-t border-slate-300/70 pt-5 text-sm text-slate-600">
            <span className="flex size-9 items-center justify-center rounded-full bg-white text-teal-800 shadow-sm" aria-hidden="true">✓</span>
            Your organization stays separate from every other workspace.
          </div>
        </section>

        <section className="rounded-[28px] border border-white/80 bg-white p-5 shadow-[0_24px_80px_-40px_rgba(15,45,48,0.45)] sm:p-7" aria-labelledby="auth-heading">
          <div className="mb-5 flex rounded-xl bg-slate-100 p-1" role="group" aria-label="Account options">
            <button type="button" onClick={() => changeMode("login")} aria-pressed={mode === "login"} className={tabClass(mode === "login")}>Sign in</button>
            <button type="button" onClick={() => changeMode("register")} aria-pressed={mode === "register"} className={tabClass(mode === "register")}>Create workspace</button>
          </div>

          <div className="mb-5">
            <p className="text-xs font-bold uppercase tracking-[0.18em] text-teal-700">
              {mode === "login" ? "Welcome back" : "Get started"}
            </p>
            <h2 id="auth-heading" className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">
              {mode === "login" ? "Sign in to your workspace" : "Create your workspace"}
            </h2>
            {mode === "register" && (
              <p className="mt-2 text-sm leading-6 text-slate-500">
                Your account will become the organization admin.
              </p>
            )}
          </div>

          {state.status === "signed_out" && state.message && <p role="status" className="mb-5 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900">{state.message}</p>}
          {serverError && <p role="alert" className="mb-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{serverError}</p>}

          <form onSubmit={submit} noValidate aria-label="Account form" className="space-y-3.5">
            {mode === "register" && (
              <div>
                <label htmlFor="organization" className="mb-1.5 block text-sm font-semibold text-slate-800">Organization name</label>
                <input id="organization" name="organization" autoComplete="organization" value={organizationName} onChange={(event) => setOrganizationName(event.target.value)} disabled={pending} aria-invalid={Boolean(errors.organization)} aria-describedby={errors.organization ? "organization-error" : undefined} className="auth-input" placeholder="North Star Store" maxLength={200} />
                {errors.organization && <p id="organization-error" className="mt-1.5 text-sm text-rose-700">{errors.organization}</p>}
              </div>
            )}
            <div>
              <label htmlFor="email" className="mb-1.5 block text-sm font-semibold text-slate-800">Email address</label>
              <input id="email" name="email" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} disabled={pending} aria-invalid={Boolean(errors.email)} aria-describedby={errors.email ? "email-error" : undefined} className="auth-input" placeholder="you@company.com" />
              {errors.email && <p id="email-error" className="mt-1.5 text-sm text-rose-700">{errors.email}</p>}
            </div>
            <div>
              <label htmlFor="password" className="mb-1.5 block text-sm font-semibold text-slate-800">Password</label>
              <input id="password" name="password" type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} value={password} onChange={(event) => setPassword(event.target.value)} disabled={pending} aria-invalid={Boolean(errors.password)} aria-describedby={errors.password ? "password-error" : undefined} className="auth-input" placeholder={mode === "login" ? "Enter your password" : "At least 12 characters"} />
              {errors.password && <p id="password-error" className="mt-1.5 text-sm text-rose-700">{errors.password}</p>}
            </div>
            <button type="submit" disabled={pending} className="mt-2 flex w-full items-center justify-center rounded-xl bg-teal-800 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-teal-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-800 disabled:cursor-wait disabled:opacity-65">
              {pending ? "Please wait…" : mode === "login" ? "Sign in" : "Create workspace"}
            </button>
          </form>
          <p className="mt-4 border-t border-slate-100 pt-4 text-center text-xs leading-5 text-slate-500">
            {mode === "login" ? "New to SupportFlow? Choose Create workspace above." : "Already have an account? Choose Sign in above."}
          </p>
        </section>
      </main>
    </div>
  );
}

function Workspace() {
  const { state, signOut } = useAuth();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (state.status !== "signed_in") return null;

  async function logout() {
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      await signOut();
    } catch {
      setError("Could not sign out. Please try again.");
    } finally {
      setPending(false);
    }
  }

  const organization = state.organization;
  return (
    <div className="min-h-screen bg-[color:var(--canvas)]">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-5 sm:px-10">
          <Brand />
          <button type="button" onClick={logout} disabled={pending} className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-800 disabled:opacity-60">
            {pending ? "Signing out…" : "Sign out"}
          </button>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-14 sm:px-10 sm:py-20">
        <p className="text-xs font-bold uppercase tracking-[0.18em] text-teal-700">Your workspace</p>
        <h1 className="mt-3 text-4xl font-semibold tracking-[-0.04em] text-slate-950 sm:text-5xl">
          Welcome to {organization.name}
        </h1>
        <p className="mt-5 max-w-2xl text-lg leading-8 text-slate-600">
          Your organization is ready. This is the starting point for the support tools being built next.
        </p>
        {error && <p role="alert" className="mt-6 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</p>}
        <section className="mt-12 max-w-xl rounded-2xl border border-slate-200 bg-white p-7 shadow-sm" aria-labelledby="details-heading">
          <h2 id="details-heading" className="text-lg font-semibold text-slate-900">Workspace details</h2>
          <dl className="mt-6 divide-y divide-slate-100 text-sm">
            <div className="flex justify-between gap-4 py-3"><dt className="text-slate-500">Organization</dt><dd className="font-medium text-slate-900">{organization.name}</dd></div>
            <div className="flex justify-between gap-4 py-3"><dt className="text-slate-500">Your role</dt><dd className="font-medium text-slate-900">{organization.role === "org_admin" ? "Organization admin" : "Reviewer"}</dd></div>
          </dl>
          <a href={`/chat/${organization.public_chat_slug}`} className="mt-6 inline-flex rounded-xl bg-teal-800 px-5 py-3 text-sm font-semibold text-white hover:bg-teal-900">Open customer chat</a>
        </section>
        {organization.role === "org_admin" && <DocumentsPanel />}
      </main>
    </div>
  );
}

function AccessDenied() {
  const { signOut } = useAuth();
  const [error, setError] = useState<string | null>(null);
  return (
    <main className="flex min-h-screen items-center justify-center bg-[color:var(--canvas)] px-6">
      <section className="w-full max-w-md rounded-2xl bg-white p-8 shadow-sm">
        <Brand />
        <h1 className="mt-8 text-2xl font-semibold text-slate-950">Workspace access unavailable</h1>
        <p className="mt-3 text-sm leading-6 text-slate-600">Your account no longer has an active organization membership.</p>
        {error && <p role="alert" className="mt-4 text-sm text-rose-700">{error}</p>}
        <button type="button" onClick={() => void signOut().catch(() => setError("Could not sign out. Please try again."))} className="mt-6 rounded-xl bg-teal-800 px-5 py-3 text-sm font-semibold text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-800">Sign out</button>
      </section>
    </main>
  );
}

export default function App() {
  const { state } = useAuth();
  if (state.status === "checking") {
    return <main className="flex min-h-screen items-center justify-center bg-[color:var(--canvas)]" role="status">Restoring your session…</main>;
  }
  if (state.status === "signed_in") return <Workspace />;
  if (state.status === "access_denied") return <AccessDenied />;
  return <AuthForm />;
}
