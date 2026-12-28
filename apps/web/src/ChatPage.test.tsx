import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import ChatPage from "./ChatPage";

beforeEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
  window.history.pushState({}, "", "/chat/org-test");
});

it("sends a message, streams a safe reply, and restores saved history", async () => {
  let historyCalls = 0;
  const fetchMock = vi.fn(async (path: string, options?: RequestInit) => {
    if (path.endsWith("/sessions")) return Response.json({
      token: "guest-token", session_id: "guest-id", organization_name: "North Star",
      expires_at: "2099-01-01T00:00:00Z",
    });
    if (path.endsWith("/conversations")) return Response.json({ id: "conversation-id" });
    if (path.endsWith("/messages") && options?.method === "GET") {
      if (historyCalls++ === 0) return Response.json({ messages: [], active_run_id: null, next_before: null });
      return Response.json({ messages: [
        { id: "customer", role: "customer", content: "Hello", created_at: "2026-01-01T00:00:00Z" },
        { id: "assistant", role: "assistant", content: "<img src=x onerror=alert(1)>", created_at: "2026-01-01T00:00:01Z" },
      ], active_run_id: null, next_before: null });
    }
    if (path.includes("/events")) return new Response(new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode('id: 1\nevent: delta\ndata: {"content":"<img src=x onerror=alert(1)>"}\n\nid: 2\nevent: done\ndata: {"content":""}\n\n'));
        controller.close();
      },
    }));
    if (path.endsWith("/messages") && options?.method === "POST") return Response.json({ message_id: "customer", run_id: "run-id" });
    throw new Error(`Unexpected ${path}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  const user = userEvent.setup();
  const view = render(<ChatPage />);
  await screen.findByRole("heading", { name: "North Star" });
  await user.type(screen.getByLabelText("Your message"), "Hello");
  await user.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
  expect(document.querySelector("img")).toBeNull();
  expect(sessionStorage.getItem("supportflow-chat:org-test")).toContain("conversation-id");
  view.unmount();
  render(<ChatPage />);
  expect(await screen.findByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
  expect(fetchMock.mock.calls.filter(([path]) => path.endsWith("/sessions"))).toHaveLength(1);
});
