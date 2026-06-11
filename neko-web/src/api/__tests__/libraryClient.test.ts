import { describe, it, expect, vi, beforeEach } from "vitest";
import { libraryApi } from "../libraryClient";

function mockFetchOnce(body: unknown, status = 200) {
  (globalThis.fetch as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as Response);
}

beforeEach(() => {
  globalThis.fetch = vi.fn();
  localStorage.clear();
});

describe("libraryApi", () => {
  it("getLibrary converts snake_case to camelCase", async () => {
    mockFetchOnce({
      series: [{ id: "s1", name: "X", source_language: "ja", target_language: "en",
                 created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" }],
      chapters: [{ id: "c1", series_id: "s1", number: 1, pages: [{ page_id: "p1", gallery_index: 0 }],
                   created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" }],
    });
    const tree = await libraryApi.getLibrary();
    expect(tree.series[0].sourceLanguage).toBe("ja");
    expect(tree.chapters[0].seriesId).toBe("s1");
    expect(tree.chapters[0].pages[0]).toEqual({ pageId: "p1", galleryIndex: 0 });
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/library", expect.anything());
  });

  it("createChapter posts snake_case body", async () => {
    mockFetchOnce({ id: "c1", series_id: "s1", number: 2, pages: [],
                    created_at: "x", updated_at: "x" });
    await libraryApi.createChapter({ seriesId: "s1", number: 2, title: "T" });
    const [url, init] = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe("/api/library/chapters");
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      series_id: "s1", number: 2, title: "T",
    });
  });

  it("addChapterPage hits the membership route", async () => {
    mockFetchOnce({ id: "c1", series_id: "s1", number: 1, pages: [{ page_id: "p" }],
                    created_at: "x", updated_at: "x" });
    await libraryApi.addChapterPage("c1", { pageId: "p", galleryIndex: 3 });
    const [url, init] = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe("/api/library/chapters/c1/pages");
    expect((init as RequestInit).method).toBe("POST");
  });

  it("removeChapterPage issues DELETE", async () => {
    mockFetchOnce({ id: "c1", series_id: "s1", number: 1, pages: [], created_at: "x", updated_at: "x" });
    await libraryApi.removeChapterPage("c1", "p");
    const [url, init] = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe("/api/library/chapters/c1/pages/p");
    expect((init as RequestInit).method).toBe("DELETE");
  });

  it("deleteSeries issues DELETE to /api/library/series/:id", async () => {
    mockFetchOnce({}, 204);
    await libraryApi.deleteSeries("s1");
    const [url, init] = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe("/api/library/series/s1");
    expect((init as RequestInit).method).toBe("DELETE");
  });
});
