import { ApiError } from "./authApi";

export type ChatSession = {
  token: string;
  session_id: string;
  organization_name: string;
  expires_at: string;
};

export type ChatMessage = {
  id: string;
  role: "customer" | "assistant" | "human";
  content: string;
  citations?: Citation[];
  created_at: string;
};

export type Citation = {
  number: number;
  chunk_id: string;
  document_id: string;
  filename: string;
  page_number: number | null;
  section: string | null;
};

export type ChatHistory = {
  messages: ChatMessage[];
  owner_state: "ai" | "pending_human" | "human" | "resolved";
  active_run_id: string | null;
  next_before: string | null;
  latest_error?: string | null;
};

async function request<T>(path: string, token?: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api/v1/chat${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { detail?: string } | null;
    throw new ApiError(response.status, payload?.detail || "Chat request failed");
  }
  return response.json() as Promise<T>;
}

export const createSession = (slug: string) =>
  request<ChatSession>("/sessions", undefined, { organization_slug: slug });
export const createConversation = (token: string) =>
  request<{ id: string }>("/conversations", token, {});
export const getHistory = (token: string, conversationId: string) =>
  request<ChatHistory>(`/conversations/${conversationId}/messages`, token);
export const sendMessage = (token: string, conversationId: string, content: string, clientMessageId: string) =>
  request<{ message_id: string; run_id: string | null }>(`/conversations/${conversationId}/messages`, token, {
    content,
    client_message_id: clientMessageId,
  });
export const requestHandoff = (token: string, conversationId: string) =>
  request<{ ticket_id: string; owner_state: "pending_human" | "human" }>(
    `/conversations/${conversationId}/handoff`, token, {},
  );

export type StreamEvent = { id: number; type: "delta" | "done" | "error" | "cancelled"; content: string };

export async function streamEvents(
  token: string,
  conversationId: string,
  runId: string,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let cursor = 0;
  let failures = 0;
  while (!signal?.aborted) {
    try {
      const response = await fetch(
        `/api/v1/chat/conversations/${conversationId}/events?run_id=${runId}&after=${cursor}`,
        { headers: { Authorization: `Bearer ${token}` }, signal },
      );
      if (!response.ok) throw new ApiError(response.status, "Could not stream the reply");
      if (!response.body) throw new Error("Streaming is unavailable");
      failures = 0;
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let boundary = buffer.indexOf("\n\n");
        while (boundary >= 0) {
          const block = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          boundary = buffer.indexOf("\n\n");
          const id = Number(block.match(/^id: (\d+)$/m)?.[1]);
          const type = block.match(/^event: (delta|done|error|cancelled)$/m)?.[1] as StreamEvent["type"] | undefined;
          const data = block.match(/^data: (.*)$/m)?.[1];
          if (!id || !type || !data || id <= cursor) continue;
          const parsed = JSON.parse(data) as { content: string };
          cursor = id;
          onEvent({ id, type, content: parsed.content });
          if (type === "done" || type === "error" || type === "cancelled") {
            await reader.cancel();
            return;
          }
        }
      }
    } catch (error) {
      if (signal?.aborted) return;
      if (error instanceof ApiError && [401, 403, 404].includes(error.status)) throw error;
      failures += 1;
      if (failures >= 5) throw error;
      await new Promise((resolve) => setTimeout(resolve, Math.min(failures * 1000, 4000)));
    }
  }
}
