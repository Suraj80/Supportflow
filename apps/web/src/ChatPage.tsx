import { useEffect, useRef, useState } from "react";

import { ApiError } from "./authApi";
import {
  createConversation,
  createSession,
  getHistory,
  requestHandoff,
  sendMessage,
  streamEvents,
} from "./chatApi";
import type { ChatMessage, ChatSession } from "./chatApi";

type StoredChat = { session: ChatSession; conversationId: string };

export default function ChatPage() {
  const slug = decodeURIComponent(window.location.pathname.split("/")[2] || "");
  const storageKey = `supportflow-chat:${slug}`;
  const [chat, setChat] = useState<StoredChat | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [loading, setLoading] = useState(true);
  const [streaming, setStreaming] = useState(false);
  const [partial, setPartial] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [expired, setExpired] = useState(false);
  const [ownerState, setOwnerState] = useState<"ai" | "pending_human" | "human" | "resolved">("ai");
  const [handoffBusy, setHandoffBusy] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const retryRef = useRef<{ content: string; id: string } | null>(null);
  const initializationRef = useRef<Promise<StoredChat | null> | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [messages, partial]);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    abortRef.current = controller;
    async function restore() {
      try {
        if (!initializationRef.current) {
          initializationRef.current = (async () => {
            const raw = sessionStorage.getItem(storageKey);
            let stored = raw ? JSON.parse(raw) as StoredChat : null;
            if (stored && stored.session.expires_at <= new Date().toISOString()) return null;
            if (!stored) {
              const session = await createSession(slug);
              const conversation = await createConversation(session.token);
              stored = { session, conversationId: conversation.id };
              sessionStorage.setItem(storageKey, JSON.stringify(stored));
            }
            return stored;
          })();
        }
        const stored = await initializationRef.current;
        if (!stored) {
          if (!cancelled) {
            setExpired(true);
            setLoading(false);
          }
          return;
        }
        const history = await getHistory(stored.session.token, stored.conversationId);
        if (cancelled) return;
        setChat(stored);
        setMessages(history.messages);
        setOwnerState(history.owner_state || "ai");
        setError(history.latest_error || null);
        setLoading(false);
        if (history.active_run_id) void follow(stored, history.active_run_id, controller);
      } catch (cause) {
        if (cancelled) return;
        setLoading(false);
        if (cause instanceof ApiError && cause.status === 401) setExpired(true);
        else setError("Could not open this chat. Check the link or try again later.");
      }
    }
    void restore();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [storageKey, slug]);

  useEffect(() => {
    if (!chat || ownerState === "ai" || expired) return;
    let active = true;
    const refresh = async () => {
      try {
        const history = await getHistory(chat.session.token, chat.conversationId);
        if (active) { setMessages(history.messages); setOwnerState(history.owner_state); }
      } catch { /* A later poll can recover from a transient failure. */ }
    };
    const timer = window.setInterval(() => void refresh(), 3000);
    return () => { active = false; window.clearInterval(timer); };
  }, [chat, ownerState, expired]);

  async function follow(stored: StoredChat, runId: string, controller: AbortController) {
    setStreaming(true);
    setPartial("");
    try {
      await streamEvents(stored.session.token, stored.conversationId, runId, (event) => {
        if (event.type === "delta") setPartial((current) => current + event.content);
        if (event.type === "error") setError(event.content);
        if (event.type === "cancelled") setPartial("");
      }, controller.signal);
      if (!controller.signal.aborted) {
        const history = await getHistory(stored.session.token, stored.conversationId);
        setMessages(history.messages);
        setOwnerState(history.owner_state || "ai");
        setPartial("");
      }
    } catch (cause) {
      if (controller.signal.aborted) return;
      if (cause instanceof ApiError && cause.status === 401) setExpired(true);
      else setError("The reply stopped streaming. Reload to reconnect.");
    } finally {
      if (!controller.signal.aborted) setStreaming(false);
    }
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!chat || streaming || !draft.trim()) return;
    const content = draft.trim();
    const clientId = retryRef.current?.content === content ? retryRef.current.id : crypto.randomUUID();
    setDraft("");
    setError(null);
    setStreaming(true);
    setMessages((current) => [...current, {
      id: clientId, role: "customer", content, created_at: new Date().toISOString(),
    }]);
    try {
      const result = await sendMessage(chat.session.token, chat.conversationId, content, clientId);
      retryRef.current = null;
      const controller = new AbortController();
      abortRef.current = controller;
      if (result.run_id) await follow(chat, result.run_id, controller);
      else {
        const history = await getHistory(chat.session.token, chat.conversationId);
        setMessages(history.messages);
        setOwnerState(history.owner_state);
        setStreaming(false);
      }
    } catch (cause) {
      retryRef.current = { content, id: clientId };
      setDraft(content);
      setMessages((current) => current.filter((message) => message.id !== clientId));
      setStreaming(false);
      if (cause instanceof ApiError && cause.status === 401) setExpired(true);
      else setError("Could not send your message. Please try again.");
    }
  }

  async function askForPerson() {
    if (!chat || handoffBusy || ownerState !== "ai") return;
    setHandoffBusy(true);
    setError(null);
    try {
      await requestHandoff(chat.session.token, chat.conversationId);
      abortRef.current?.abort();
      setPartial("");
      setStreaming(false);
      const history = await getHistory(chat.session.token, chat.conversationId);
      setMessages(history.messages);
      setOwnerState(history.owner_state);
    } catch (cause) {
      setError(cause instanceof ApiError && cause.status === 401
        ? "This chat session expired. Start a new chat."
        : "Could not request a person. Please try again.");
    } finally { setHandoffBusy(false); }
  }

  async function startFresh() {
    sessionStorage.removeItem(storageKey);
    initializationRef.current = null;
    setExpired(false);
    setLoading(true);
    setMessages([]);
    setPartial("");
    setOwnerState("ai");
    try {
      const session = await createSession(slug);
      const conversation = await createConversation(session.token);
      const stored = { session, conversationId: conversation.id };
      sessionStorage.setItem(storageKey, JSON.stringify(stored));
      setChat(stored);
      setError(null);
    } catch {
      setError("Could not start a new chat. Please try again later.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="flex h-dvh min-h-0 flex-col bg-[color:var(--canvas)]">
      <header className="shrink-0 border-b border-slate-200 bg-white px-5 py-4">
        <div className="mx-auto max-w-3xl">
          <p className="text-xs font-bold uppercase tracking-[0.16em] text-teal-700">SupportFlow chat</p>
          <h1 className="text-xl font-semibold text-slate-900">{chat?.session.organization_name || "Customer support"}</h1>
        </div>
      </header>
      <section className="mx-auto flex min-h-0 w-full max-w-3xl flex-1 flex-col" aria-label="Conversation">
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-6" role="log" aria-live="polite">
          {loading && <p className="text-sm text-slate-500">Opening chat…</p>}
          {!loading && !expired && messages.length === 0 && (
            <div className="rounded-2xl bg-white p-5 text-sm leading-6 text-slate-600 shadow-sm">
              Ask a question. Answers about store policies include sources when the store has uploaded documents. Orders and refunds are not available here yet.
            </div>
          )}
          <div className="space-y-4">
            {messages.map((message) => (
              <article key={message.id} className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-6 whitespace-pre-wrap ${message.role === "customer" ? "ml-auto bg-teal-800 text-white" : "bg-white text-slate-800 shadow-sm"}`}>
                <span className="sr-only">{message.role === "customer" ? "You" : message.role === "human" ? "Staff" : "Assistant"}: </span>{message.content}
                {message.citations && message.citations.length > 0 && (
                  <div className="mt-3 border-t border-slate-100 pt-2 text-xs text-slate-600">
                    <p className="font-semibold">Sources</p>
                    <ol className="mt-1 space-y-1">
                      {message.citations.map((citation) => (
                        <li key={citation.chunk_id}>
                          [{citation.number}] {citation.filename}
                          {citation.page_number ? `, page ${citation.page_number}` : citation.section ? `, ${citation.section}` : ""}
                        </li>
                      ))}
                    </ol>
                  </div>
                )}
              </article>
            ))}
            {partial && <article className="max-w-[85%] rounded-2xl bg-white px-4 py-3 text-sm leading-6 whitespace-pre-wrap text-slate-800 shadow-sm"><span className="sr-only">Assistant: </span>{partial}</article>}
          </div>
          <div ref={bottomRef} />
        </div>
        <div className="shrink-0 border-t border-slate-200 bg-white px-5 py-4">
          {error && <p role="alert" className="mb-3 text-sm text-rose-700">{error}</p>}
          {ownerState !== "ai" && !expired && <p className="mb-3 text-sm font-medium text-teal-800">{ownerState === "pending_human" ? "A person has been requested. You can keep sending messages while you wait." : ownerState === "human" ? "A team member is handling this conversation." : "This conversation is resolved. Start a new chat for another question."}</p>}
          {expired || ownerState === "resolved" ? (
            <div className="flex items-center justify-between gap-3">
              <p className="text-sm text-slate-700">{expired ? "This chat session expired." : "This conversation is closed."}</p>
              <button type="button" onClick={() => void startFresh()} className="rounded-xl bg-teal-800 px-4 py-2 text-sm font-semibold text-white">Start a new chat</button>
            </div>
          ) : (
            <form onSubmit={(event) => void submit(event)} className="mx-auto flex max-w-3xl gap-3">
              <label htmlFor="chat-message" className="sr-only">Your message</label>
              <input id="chat-message" value={draft} onChange={(event) => setDraft(event.target.value)} disabled={loading || streaming || !chat} maxLength={2000} placeholder="Type your message" className="auth-input min-w-0 flex-1" />
              <button type="submit" disabled={loading || streaming || !draft.trim()} className="rounded-xl bg-teal-800 px-5 py-2 text-sm font-semibold text-white disabled:opacity-50">Send</button>
            </form>
          )}
          {!expired && ownerState === "ai" && chat && <button type="button" onClick={() => void askForPerson()} disabled={handoffBusy} className="mx-auto mt-3 block text-xs font-semibold text-teal-800 hover:underline disabled:opacity-50">{handoffBusy ? "Requesting a person…" : "Talk to a person"}</button>}
          <p role="status" className="mx-auto mt-2 max-w-3xl text-xs text-slate-500">{streaming ? "Assistant is replying…" : "Replies may take a moment."}</p>
        </div>
      </section>
    </main>
  );
}
