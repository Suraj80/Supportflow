import { useState } from "react";

import { useAuth } from "./AuthProvider";
import DocumentsPanel from "./DocumentsPanel";
import InboxPanel, { RecentTickets } from "./InboxPanel";

type Section = "overview" | "knowledge" | "inbox";

export default function Dashboard() {
  const { state, signOut } = useAuth();
  const [section, setSection] = useState<Section>("overview");
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState<string | null>(null);
  if (state.status !== "signed_in") return null;

  const organization = state.organization;
  const isAdmin = organization.role === "org_admin";
  const chatUrl = `/chat/${organization.public_chat_slug}`;

  async function logout() {
    if (signingOut) return;
    setSigningOut(true);
    setSignOutError(null);
    try {
      await signOut();
    } catch {
      setSignOutError("Could not sign out. Please try again.");
      setSigningOut(false);
    }
  }

  return (
    <div className="min-h-dvh bg-[#f5f7f6] text-slate-900 md:flex">
      <aside className="border-b border-slate-200 bg-white px-5 py-5 md:flex md:w-64 md:shrink-0 md:flex-col md:border-b-0 md:border-r md:px-5 md:py-7">
        <div className="flex items-center justify-between gap-3 md:justify-start">
          <div className="flex items-center gap-3" aria-label="SupportFlow">
            <span className="flex size-10 items-center justify-center rounded-xl bg-teal-800 text-lg font-bold text-white">S</span>
            <span className="text-lg font-semibold tracking-tight">SupportFlow</span>
          </div>
          <span className="rounded-full bg-teal-50 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider text-teal-800 md:hidden">Workspace</span>
        </div>

        <div className="mt-7 hidden rounded-xl border border-slate-200 bg-slate-50 p-3 md:block">
          <p className="text-[11px] font-semibold uppercase tracking-widest text-slate-500">Current workspace</p>
          <p className="mt-1 truncate text-sm font-semibold">{organization.name}</p>
          <p className="mt-0.5 text-xs text-slate-500">{isAdmin ? "Organization admin" : "Reviewer"}</p>
        </div>

        <nav className="mt-5 flex gap-2 overflow-x-auto md:mt-8 md:block md:space-y-1" aria-label="Workspace navigation">
          <button type="button" onClick={() => setSection("overview")} aria-current={section === "overview" ? "page" : undefined} className={`shrink-0 rounded-xl px-4 py-2.5 text-left text-sm font-medium md:w-full ${section === "overview" ? "bg-teal-800 text-white" : "text-slate-600 hover:bg-slate-100"}`}>Overview</button>
          {isAdmin && <button type="button" onClick={() => setSection("knowledge")} aria-current={section === "knowledge" ? "page" : undefined} className={`shrink-0 rounded-xl px-4 py-2.5 text-left text-sm font-medium md:w-full ${section === "knowledge" ? "bg-teal-800 text-white" : "text-slate-600 hover:bg-slate-100"}`}>Knowledge documents</button>}
          <a href={chatUrl} className="block shrink-0 rounded-xl px-4 py-2.5 text-sm font-medium text-slate-600 hover:bg-slate-100">Customer chat <span aria-hidden="true">↗</span></a>
          <button type="button" onClick={() => setSection("inbox")} aria-current={section === "inbox" ? "page" : undefined} className={`shrink-0 rounded-xl px-4 py-2.5 text-left text-sm font-medium md:w-full ${section === "inbox" ? "bg-teal-800 text-white" : "text-slate-600 hover:bg-slate-100"}`}>Inbox</button>
          <span className="hidden rounded-xl px-4 py-2.5 text-sm text-slate-400 md:block">Approvals <span className="ml-1 text-xs">Soon</span></span>
        </nav>

        <div className="mt-auto hidden border-t border-slate-100 pt-5 text-xs leading-5 text-slate-500 md:block">A calmer place to run customer support.</div>
      </aside>

      <div className="min-w-0 flex-1">
        <header className="flex items-center justify-between gap-4 border-b border-slate-200 bg-white px-5 py-4 sm:px-8 lg:px-10">
          <p className="truncate text-sm text-slate-500">Workspace <span className="mx-2 text-slate-300">/</span> <span className="font-medium text-slate-800">{section === "overview" ? "Overview" : section === "knowledge" ? "Knowledge documents" : "Inbox"}</span></p>
          <button type="button" onClick={() => void logout()} disabled={signingOut} className="shrink-0 rounded-lg border border-slate-200 px-3.5 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60">{signingOut ? "Signing out…" : "Sign out"}</button>
        </header>

        <main className="mx-auto max-w-7xl px-5 py-7 sm:px-8 sm:py-9 lg:px-10">
          {signOutError && <p role="alert" className="mb-5 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">{signOutError}</p>}
          {section === "inbox" ? (
            <>
              <p className="text-xs font-bold uppercase tracking-[0.16em] text-teal-700">Support inbox</p>
              <h1 className="mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">Human conversations</h1>
              <p className="mt-2 text-sm text-slate-600">Claim a customer handoff, reply, and resolve it when finished.</p>
              <InboxPanel />
            </>
          ) : section === "knowledge" && isAdmin ? (
            <>
              <p className="text-xs font-bold uppercase tracking-[0.16em] text-teal-700">Knowledge base</p>
              <h1 className="mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">Give chat reliable answers</h1>
              <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">Add the policies your customers ask about. Ready documents are searchable in customer chat.</p>
              <DocumentsPanel />
            </>
          ) : (
            <>
              <div className="flex flex-wrap items-end justify-between gap-4">
                <div>
                  <p className="text-xs font-bold uppercase tracking-[0.16em] text-teal-700">Overview</p>
                  <h1 className="mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">Welcome to {organization.name}</h1>
                  <p className="mt-2 text-sm text-slate-600">Here is what your support workspace could look like as it grows.</p>
                </div>
                <span className="rounded-full border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800">Dashboard preview · sample data</span>
              </div>

              <section className="relative mt-7 overflow-hidden rounded-3xl bg-teal-950 p-7 text-white sm:p-9" aria-labelledby="dashboard-hero-heading">
                <div className="absolute -right-14 -top-20 size-72 rounded-full border border-teal-400/20 bg-teal-700/20" aria-hidden="true" />
                <div className="absolute -bottom-32 right-28 size-64 rounded-full border border-teal-400/20" aria-hidden="true" />
                <div className="relative grid gap-8 lg:grid-cols-[1.2fr_0.8fr] lg:items-center">
                  <div>
                    <p className="text-xs font-bold uppercase tracking-[0.2em] text-teal-200">SupportFlow workspace</p>
                    <h2 id="dashboard-hero-heading" className="mt-3 max-w-lg text-3xl font-semibold leading-tight tracking-tight sm:text-4xl">Helpful answers start with your knowledge.</h2>
                    <p className="mt-4 max-w-lg text-sm leading-6 text-teal-50/80">Upload your policies, try the customer chat, and shape a support experience that stays grounded in your store’s information.</p>
                    <div className="mt-6 flex flex-wrap gap-3">
                      {isAdmin && <button type="button" onClick={() => setSection("knowledge")} className="rounded-xl bg-white px-4 py-2.5 text-sm font-semibold text-teal-950 hover:bg-teal-50">Manage knowledge</button>}
                      <a href={chatUrl} className="rounded-xl border border-white/40 px-4 py-2.5 text-sm font-semibold text-white hover:bg-white/10">Open customer chat ↗</a>
                    </div>
                  </div>
                  <div className="rounded-2xl border border-white/15 bg-white/10 p-4 shadow-2xl backdrop-blur-sm sm:p-5">
                    <div className="flex items-center gap-2 border-b border-white/15 pb-3 text-xs font-semibold text-teal-50"><span className="size-2 rounded-full bg-emerald-300" /> Answer preview</div>
                    <p className="mt-4 rounded-xl bg-white/10 p-3 text-sm text-teal-50">“What is your return window?”</p>
                    <p className="mt-3 rounded-xl bg-white p-3 text-sm leading-6 text-slate-700">Add a returns policy and chat can answer with a citation to your document.</p>
                    <p className="mt-3 text-[11px] text-teal-100/70">Example conversation · no live customer data</p>
                  </div>
                </div>
              </section>

              <section className="mt-7 grid gap-4 sm:grid-cols-3" aria-label="Preview metrics">
                {[
                  ["Conversations", "128", "+12% this month", "bg-teal-50 text-teal-700"],
                  ["Questions answered", "86%", "From your knowledge base", "bg-sky-50 text-sky-700"],
                  ["Needs review", "12", "Ready for your team", "bg-amber-50 text-amber-700"],
                ].map(([label, value, detail, color]) => (
                  <div key={label} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <div className="flex items-start justify-between gap-2"><p className="text-sm font-medium text-slate-500">{label}</p><span className={`rounded-lg px-2 py-1 text-[10px] font-bold uppercase ${color}`}>Sample</span></div>
                    <p className="mt-4 text-3xl font-semibold tracking-tight">{value}</p>
                    <p className="mt-1 text-xs text-slate-500">{detail}</p>
                  </div>
                ))}
              </section>

              <div className="mt-7 grid gap-5 xl:grid-cols-[1.4fr_1fr]">
                <RecentTickets onOpen={() => setSection("inbox")} />
                <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="setup-heading">
                  <h2 id="setup-heading" className="font-semibold">Get started</h2>
                  <p className="mt-1 text-xs text-slate-500">The working features in your workspace.</p>
                  <ol className="mt-5 space-y-5">
                    <li className="flex gap-3"><span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-teal-100 text-xs font-bold text-teal-800">1</span><div><p className="text-sm font-semibold">Add your store policies</p><p className="mt-1 text-xs leading-5 text-slate-500">Upload PDF, Markdown, or text documents.</p>{isAdmin && <button type="button" onClick={() => setSection("knowledge")} className="mt-2 text-xs font-semibold text-teal-800 hover:underline">Manage documents →</button>}</div></li>
                    <li className="flex gap-3"><span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-teal-100 text-xs font-bold text-teal-800">2</span><div><p className="text-sm font-semibold">Try customer chat</p><p className="mt-1 text-xs leading-5 text-slate-500">See how answers and citations appear.</p><a href={chatUrl} className="mt-2 inline-block text-xs font-semibold text-teal-800 hover:underline">Open chat →</a></div></li>
                    <li className="flex gap-3"><span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-teal-100 text-xs font-bold text-teal-800">3</span><div><p className="text-sm font-semibold">Handle human handoffs</p><p className="mt-1 text-xs leading-5 text-slate-500">Claim and reply from the inbox.</p><button type="button" onClick={() => setSection("inbox")} className="mt-2 text-xs font-semibold text-teal-800 hover:underline">Open inbox →</button></div></li>
                  </ol>
                </section>
              </div>
            </>
          )}
        </main>
      </div>
    </div>
  );
}
