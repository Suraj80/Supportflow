import { useCallback, useEffect, useRef, useState } from "react";

import { useAuth } from "./AuthProvider";

export type Ticket = {
  id: string;
  conversation_id: string;
  status: "open" | "claimed" | "resolved";
  reason: string;
  summary: string;
  sources: Array<{ filename?: string; section?: string | null; page_number?: number | null }>;
  attempted_actions: Array<{ outcome?: string }>;
  owner_version: number;
  assigned_user_id: string | null;
  assigned_to_me: boolean;
  updated_at: string;
};

type StaffMessage = { id: string; role: "customer" | "assistant" | "human"; content: string; created_at: string };
type Detail = Ticket & { messages: StaffMessage[] };

async function readError(response: Response): Promise<string> {
  const payload = await response.json().catch(() => null) as { detail?: string } | null;
  return payload?.detail || "Request failed. Please try again.";
}

export function RecentTickets({ onOpen }: { onOpen: () => void }) {
  const { authFetch } = useAuth();
  const [tickets, setTickets] = useState<Ticket[]>([]);
  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const response = await authFetch("/inbox/tickets?limit=3");
        if (response.ok && active) setTickets(await response.json() as Ticket[]);
      } catch { /* The inbox remains available from navigation. */ }
    }
    void load();
    const timer = window.setInterval(() => void load(), 10000);
    return () => { active = false; window.clearInterval(timer); };
  }, [authFetch]);
  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm" aria-labelledby="activity-heading">
      <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4"><h2 id="activity-heading" className="font-semibold">Recent handoffs</h2><button type="button" onClick={onOpen} className="text-xs font-semibold text-teal-800 hover:underline">Open inbox</button></div>
      {tickets.length === 0 ? <p className="px-5 py-7 text-sm text-slate-500">No handoffs yet. Customer requests will appear here.</p> : (
        <ul className="divide-y divide-slate-100">{tickets.map((ticket) => <li key={ticket.id} className="flex items-center gap-3 px-5 py-4"><span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-teal-50 text-xs font-bold text-teal-800">H</span><div className="min-w-0 flex-1"><p className="truncate text-sm font-semibold">{ticket.summary || "Customer handoff"}</p><p className="mt-1 text-xs text-slate-500">{ticket.reason.replaceAll("_", " ")}</p></div><span className="shrink-0 rounded-full bg-slate-100 px-2 py-1 text-xs font-medium capitalize text-slate-600">{ticket.status}</span></li>)}</ul>
      )}
    </section>
  );
}

export default function InboxPanel() {
  const { authFetch, state } = useAuth();
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const retryRef = useRef<{ content: string; id: string } | null>(null);

  const refresh = useCallback(async () => {
    const response = await authFetch("/inbox/tickets");
    if (!response.ok) throw new Error(await readError(response));
    const rows = await response.json() as Ticket[];
    setTickets(rows);
    setSelectedId((current) => current || rows[0]?.id || null);
  }, [authFetch]);

  const refreshDetail = useCallback(async (id: string) => {
    const response = await authFetch(`/inbox/tickets/${id}`);
    if (!response.ok) throw new Error(await readError(response));
    setDetail(await response.json() as Detail);
  }, [authFetch]);

  useEffect(() => {
    void refresh().catch((cause) => setError(cause instanceof Error ? cause.message : "Could not load inbox."));
    const timer = window.setInterval(() => void refresh().catch(() => undefined), 5000);
    return () => window.clearInterval(timer);
  }, [refresh]);
  useEffect(() => {
    if (!selectedId) { setDetail(null); return; }
    void refreshDetail(selectedId).catch((cause) => setError(cause instanceof Error ? cause.message : "Could not load ticket."));
    const timer = window.setInterval(() => void refreshDetail(selectedId).catch(() => undefined), 4000);
    return () => window.clearInterval(timer);
  }, [refreshDetail, selectedId]);

  async function action(kind: "claim" | "release" | "resolve") {
    if (!detail || busy) return;
    setBusy(true);
    setError(null);
    try {
      const response = await authFetch(`/inbox/tickets/${detail.id}/${kind}`, {
        method: "POST",
        headers: kind === "claim" ? { "Content-Type": "application/json" } : undefined,
        body: kind === "claim" ? JSON.stringify({ expected_version: detail.owner_version }) : undefined,
      });
      if (!response.ok) throw new Error(await readError(response));
      await Promise.all([refresh(), refreshDetail(detail.id)]);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Request failed.");
      await refreshDetail(detail.id).catch(() => undefined);
    } finally { setBusy(false); }
  }

  async function sendReply(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!detail || !draft.trim() || busy) return;
    const content = draft.trim();
    const clientId = retryRef.current?.content === content ? retryRef.current.id : crypto.randomUUID();
    retryRef.current = { content, id: clientId };
    setBusy(true);
    setError(null);
    try {
      const response = await authFetch(`/inbox/tickets/${detail.id}/reply`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content, client_message_id: clientId }),
      });
      if (!response.ok) throw new Error(await readError(response));
      retryRef.current = null;
      setDraft("");
      await Promise.all([refresh(), refreshDetail(detail.id)]);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not send reply.");
    } finally { setBusy(false); }
  }

  const isAdmin = state.status === "signed_in" && state.organization.role === "org_admin";
  return (
    <section className="mt-7 grid min-h-[28rem] overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm lg:grid-cols-[18rem_1fr]" aria-label="Support inbox">
      <div className="border-b border-slate-200 lg:border-b-0 lg:border-r"><div className="border-b border-slate-100 px-5 py-4"><h2 className="font-semibold">Tickets</h2><p className="text-xs text-slate-500">{tickets.length} recent handoffs</p></div><ul className="max-h-72 overflow-y-auto lg:max-h-[40rem]">{tickets.map((ticket) => <li key={ticket.id}><button type="button" onClick={() => setSelectedId(ticket.id)} className={`w-full border-b border-slate-100 px-5 py-4 text-left hover:bg-slate-50 ${selectedId === ticket.id ? "bg-teal-50" : ""}`}><p className="truncate text-sm font-semibold">{ticket.summary || "Customer handoff"}</p><p className="mt-1 text-xs capitalize text-slate-500">{ticket.status} · {ticket.reason.replaceAll("_", " ")}</p></button></li>)}{tickets.length === 0 && <li className="px-5 py-5 text-sm text-slate-500">No tickets yet.</li>}</ul></div>
      <div className="min-w-0 p-5 sm:p-6">
        {error && <p role="alert" className="mb-4 rounded-xl bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
        {!detail ? <p className="text-sm text-slate-500">Select a ticket to view the conversation.</p> : <>
          <div className="flex flex-wrap items-start justify-between gap-3"><div><p className="text-xs font-bold uppercase tracking-widest text-teal-700">{detail.status}</p><h3 className="mt-1 text-xl font-semibold">Customer conversation</h3></div><div className="flex flex-wrap gap-2">{detail.status === "open" && <button type="button" disabled={busy} onClick={() => void action("claim")} className="rounded-lg bg-teal-800 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50">Claim ticket</button>}{detail.status === "claimed" && (detail.assigned_to_me || isAdmin) && <button type="button" disabled={busy} onClick={() => void action("release")} className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold disabled:opacity-50">Release</button>}{detail.assigned_to_me && detail.status === "claimed" && <button type="button" disabled={busy} onClick={() => void action("resolve")} className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold disabled:opacity-50">Resolve</button>}</div></div>
          <div className="mt-5 rounded-xl bg-slate-50 p-4"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Handoff summary</p><p className="mt-2 text-sm leading-6 text-slate-700">{detail.summary}</p>{detail.sources.length > 0 && <p className="mt-2 text-xs text-slate-500">Sources: {detail.sources.map((source) => source.filename).filter(Boolean).join(", ")}</p>}</div>
          <div className="mt-5 max-h-80 space-y-3 overflow-y-auto" role="log" aria-label="Ticket messages">{detail.messages.map((message) => <div key={message.id} className={`rounded-xl p-3 text-sm ${message.role === "customer" ? "bg-slate-100" : "bg-teal-50"}`}><p className="mb-1 text-xs font-semibold capitalize text-slate-500">{message.role === "human" ? "Staff" : message.role}</p><p className="whitespace-pre-wrap">{message.content}</p></div>)}</div>
          {detail.assigned_to_me && detail.status === "claimed" && <form onSubmit={(event) => void sendReply(event)} className="mt-5 flex gap-2"><label htmlFor="staff-reply" className="sr-only">Reply to customer</label><input id="staff-reply" value={draft} onChange={(event) => setDraft(event.target.value)} maxLength={2000} placeholder="Reply to customer" className="auth-input min-w-0 flex-1" /><button type="submit" disabled={busy || !draft.trim()} className="rounded-lg bg-teal-800 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">Send</button></form>}
        </>}
      </div>
    </section>
  );
}
