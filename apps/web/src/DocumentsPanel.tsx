import { useEffect, useState } from "react";

import { useAuth } from "./AuthProvider";

type Document = {
  id: string;
  filename: string;
  byte_size: number;
  status: "queued" | "processing" | "ready" | "failed";
  error: string | null;
  active_generation: number;
  created_at: string;
};

async function errorMessage(response: Response): Promise<string> {
  const payload = await response.json().catch(() => null) as { detail?: string } | null;
  return payload?.detail || "Request failed. Please try again.";
}

export default function DocumentsPanel() {
  const { authFetch } = useAuth();
  const [documents, setDocuments] = useState<Document[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function refresh() {
      try {
        const response = await authFetch("/documents");
        if (!response.ok) throw new Error(await errorMessage(response));
        const rows = await response.json() as Document[];
        if (!cancelled) setDocuments(rows);
      } catch (cause) {
        if (!cancelled) setError(cause instanceof Error ? cause.message : "Could not load documents.");
      }
    }
    void refresh();
    const timer = window.setInterval(() => { void refresh(); }, 5000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [authFetch]);

  async function refreshNow() {
    const response = await authFetch("/documents");
    if (!response.ok) throw new Error(await errorMessage(response));
    setDocuments(await response.json() as Document[]);
  }

  async function upload(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || busy) return;
    if (file.size > 10 * 1024 * 1024) {
      setError("Choose a file smaller than 10 MB.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const body = new FormData();
      body.append("file", file);
      const response = await authFetch("/documents", { method: "POST", body });
      if (!response.ok) throw new Error(await errorMessage(response));
      setFile(null);
      const input = document.getElementById("knowledge-file") as HTMLInputElement | null;
      if (input) input.value = "";
      await refreshNow();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Upload failed.");
    } finally {
      setBusy(false);
    }
  }

  async function act(documentId: string, action: "delete" | "reindex") {
    setBusy(true);
    setError(null);
    try {
      const response = await authFetch(
        `/documents/${documentId}${action === "reindex" ? "/reindex" : ""}`,
        { method: action === "delete" ? "DELETE" : "POST" },
      );
      if (!response.ok) throw new Error(await errorMessage(response));
      await refreshNow();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Request failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="mt-8 max-w-3xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm" aria-labelledby="knowledge-heading">
      <h2 id="knowledge-heading" className="text-xl font-semibold text-slate-900">Knowledge documents</h2>
      <p className="mt-2 text-sm text-slate-600">Upload policies to give customer chat cited answers. PDF, Markdown, or text; up to 10 MB.</p>
      <form onSubmit={(event) => void upload(event)} className="mt-5 flex flex-wrap items-center gap-3">
        <label htmlFor="knowledge-file" className="sr-only">Policy document</label>
        <input id="knowledge-file" type="file" accept=".pdf,.md,.txt" onChange={(event) => setFile(event.target.files?.[0] || null)} className="max-w-full text-sm" />
        <button type="submit" disabled={!file || busy} className="rounded-xl bg-teal-800 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Working…" : "Upload document"}</button>
      </form>
      {error && <p role="alert" className="mt-4 text-sm text-rose-700">{error}</p>}
      <ul className="mt-6 divide-y divide-slate-100">
        {documents.map((item) => (
          <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
            <div className="min-w-0">
              <p className="break-all font-medium text-slate-900">{item.filename}</p>
              <p className="text-slate-500">{item.status}{item.active_generation > 0 && item.status !== "ready" ? " (previous version searchable)" : ""}</p>
              {item.error && <p className="text-rose-700">{item.error}</p>}
            </div>
            <div className="flex gap-2">
              <button type="button" disabled={busy || item.status === "queued" || item.status === "processing"} onClick={() => void act(item.id, "reindex")} className="rounded-lg border border-slate-200 px-3 py-1.5 font-medium text-slate-700 disabled:opacity-50">Reindex</button>
              <button type="button" disabled={busy} onClick={() => void act(item.id, "delete")} className="rounded-lg border border-rose-200 px-3 py-1.5 font-medium text-rose-700 disabled:opacity-50">Delete</button>
            </div>
          </li>
        ))}
        {documents.length === 0 && <li className="py-4 text-sm text-slate-500">No documents uploaded yet.</li>}
      </ul>
    </section>
  );
}
