import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import "fake-indexeddb/auto";
import { useReaderImage } from "../useReaderImage";
import { libraryDb, _resetDbForTesting } from "../../db/libraryDb";

vi.mock("../../api/client", () => ({
  api: { getArtifactBlob: vi.fn() },
}));

let created: string[] = [];
let revoked: string[] = [];

beforeEach(() => {
  _resetDbForTesting();
  vi.clearAllMocks();
  created = [];
  revoked = [];
  let n = 0;
  vi.stubGlobal("URL", {
    createObjectURL: vi.fn(() => {
      const u = `blob:mock/${n++}`;
      created.push(u);
      return u;
    }),
    revokeObjectURL: vi.fn((u: string) => revoked.push(u)),
  });
});

async function seedPage(renderDone: boolean) {
  const db = await libraryDb();
  await db.put("pages", {
    id: "p1", chapterId: "c1", serverPageId: "srv1", sortOrder: 0,
    originalBlob: new Blob([new Uint8Array([9])], { type: "image/png" }),
  });
  return { pageId: "srv1", sortOrder: 0, renderDone };
}

describe("useReaderImage", () => {
  it("loads the render artifact when translated + renderDone", async () => {
    const { api } = await import("../../api/client");
    (api.getArtifactBlob as ReturnType<typeof vi.fn>).mockResolvedValue(
      new Blob([new Uint8Array([1])], { type: "image/png" }),
    );
    const page = await seedPage(true);
    const { result } = renderHook(() =>
      useReaderImage({ page, view: "translated", active: true }),
    );
    await waitFor(() => expect(result.current.url).not.toBeNull());
    expect(api.getArtifactBlob).toHaveBeenCalledWith("srv1", "render");
    expect(result.current.untranslated).toBe(false);
  });

  it("falls back to the original blob when translated + !renderDone (no render fetch)", async () => {
    const { api } = await import("../../api/client");
    const page = await seedPage(false);
    const { result } = renderHook(() =>
      useReaderImage({ page, view: "translated", active: true }),
    );
    await waitFor(() => expect(result.current.url).not.toBeNull());
    expect(api.getArtifactBlob).not.toHaveBeenCalled();
    expect(result.current.untranslated).toBe(true);
  });

  it("loads the original blob in original view and revokes on unmount", async () => {
    const page = await seedPage(true);
    const { result, unmount } = renderHook(() =>
      useReaderImage({ page, view: "original", active: true }),
    );
    await waitFor(() => expect(result.current.url).not.toBeNull());
    expect(result.current.untranslated).toBe(false);
    unmount();
    expect(revoked).toEqual(created);
  });

  it("does not load when inactive", async () => {
    const page = await seedPage(true);
    const { result } = renderHook(() =>
      useReaderImage({ page, view: "translated", active: false }),
    );
    await new Promise((r) => setTimeout(r, 0));
    expect(result.current.url).toBeNull();
  });

  it("falls back to the original blob when the render fetch throws", async () => {
    const { api } = await import("../../api/client");
    (api.getArtifactBlob as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("boom"));
    const page = await seedPage(true);
    const { result } = renderHook(() =>
      useReaderImage({ page, view: "translated", active: true }),
    );
    await waitFor(() => expect(result.current.url).not.toBeNull());
    expect(api.getArtifactBlob).toHaveBeenCalledWith("srv1", "render");
    expect(result.current.untranslated).toBe(true);
  });
});
