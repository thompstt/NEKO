import { describe, it, expect, vi, beforeEach } from "vitest";
import { EventStream } from "../eventStream";

function mockSSEResponse(lines: string[]): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    start(controller) {
      for (const line of lines) {
        controller.enqueue(encoder.encode(line + "\n"));
      }
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

beforeEach(() => {
  mockFetch.mockReset();
  localStorage.clear();
});

describe("EventStream", () => {
  it("parses SSE data lines into events", async () => {
    const event = JSON.stringify({
      type: "stage_completed",
      page_id: "p1",
      stage: "detect",
    });
    mockFetch.mockResolvedValueOnce(
      mockSSEResponse([`data: ${event}`, ""]),
    );

    const es = new EventStream();
    const events: unknown[] = [];
    es.onEvent = (e) => events.push(e);
    await es.connect();

    expect(events).toHaveLength(1);
    expect(events[0]).toEqual({
      type: "stage_completed",
      pageId: "p1",
      stage: "detect",
    });
  });

  it("ignores keepalive comments", async () => {
    mockFetch.mockResolvedValueOnce(
      mockSSEResponse([": keepalive", ""]),
    );

    const es = new EventStream();
    const events: unknown[] = [];
    es.onEvent = (e) => events.push(e);
    await es.connect();

    expect(events).toHaveLength(0);
  });

  it("includes auth header when token is set", async () => {
    localStorage.setItem("authToken", "tok");
    mockFetch.mockResolvedValueOnce(mockSSEResponse([]));

    const es = new EventStream();
    await es.connect();

    const [, opts] = mockFetch.mock.calls[0];
    expect(opts.headers.Authorization).toBe("Bearer tok");
  });
});
