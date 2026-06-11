import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { api } from "../client";

describe("gallery api client", () => {
  beforeEach(() => {
    localStorage.clear();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("resolveGallery maps snake_case response to camelCase", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          gallery_id: 1234567,
          title: "T",
          title_japanese: "テスト",
          language: "japanese",
          page_count: 42,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const info = await api.resolveGallery("https://hitomi.la/reader/1234567.html");
    expect(info).toEqual({
      galleryId: 1234567,
      title: "T",
      titleJapanese: "テスト",
      language: "japanese",
      pageCount: 42,
    });
    const calledUrl = fetchMock.mock.calls[0][0] as string;
    expect(calledUrl).toContain("/api/gallery/resolve?url=");
    expect(calledUrl).toContain(encodeURIComponent("https://hitomi.la/reader/1234567.html"));
  });

  it("createPageFromGallery posts snake_case body and maps response", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({ page_id: "abc", created_at: "2026-06-11T00:00:00Z" }),
        { status: 201, headers: { "Content-Type": "application/json" } },
      ),
    );

    const res = await api.createPageFromGallery(1234567, 3);
    expect(res).toEqual({ pageId: "abc", createdAt: "2026-06-11T00:00:00Z" });
    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      gallery_id: 1234567,
      index: 3,
    });
  });

  it("resolveGallery throws ApiError on 400", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "bad url" }), { status: 400 }),
    );
    await expect(api.resolveGallery("garbage")).rejects.toMatchObject({ status: 400 });
  });
});
