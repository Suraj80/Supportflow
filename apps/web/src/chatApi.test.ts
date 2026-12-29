import { beforeEach, describe, expect, it, vi } from "vitest";

import { streamEvents } from "./chatApi";

function sse(chunks: string[]): Response {
  return new Response(new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(new TextEncoder().encode(chunk));
      controller.close();
    },
  }), { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

describe("chat event stream", () => {
  beforeEach(() => vi.unstubAllGlobals());

  it("reconnects from the last event ID without repeating a delta", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(sse([
        'id: 4\nevent: delta\ndata: {"content":"Hel',
        'lo"}\n\n',
      ]))
      .mockResolvedValueOnce(sse([
        'id: 5\nevent: delta\ndata: {"content":" world"}\n\n',
        'id: 6\nevent: done\ndata: {"content":""}\n\n',
      ]));
    vi.stubGlobal("fetch", fetchMock);
    const events: string[] = [];
    await streamEvents("guest-token", "conversation", "run", (event) => {
      events.push(`${event.type}:${event.content}`);
    });
    expect(events).toEqual(["delta:Hello", "delta: world", "done:"]);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[1][0]).toContain("after=4");
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe("Bearer guest-token");
  });

  it("stops reconnecting when a human handoff cancels the run", async () => {
    const fetchMock = vi.fn().mockResolvedValue(sse([
      'id: 8\nevent: delta\ndata: {"content":"Partial answer"}\n\n',
      'id: 9\nevent: cancelled\ndata: {"content":"A person will continue this conversation."}\n\n',
    ]));
    vi.stubGlobal("fetch", fetchMock);
    const events: string[] = [];
    await streamEvents("guest-token", "conversation", "run", (event) => {
      events.push(event.type);
    });
    expect(events).toEqual(["delta", "cancelled"]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
