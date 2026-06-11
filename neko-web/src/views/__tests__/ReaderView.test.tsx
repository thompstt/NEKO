import "@testing-library/jest-dom";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router";
import "fake-indexeddb/auto";
import ReaderView from "../ReaderView";
import { libraryDb, _resetDbForTesting } from "../../db/libraryDb";
import { useReaderStore } from "../../stores/readerStore";

vi.mock("../../api/client", () => ({
  api: {
    getPage: vi.fn(async () => ({ completedStages: ["render"] })),
    getArtifactBlob: vi.fn(async () => new Blob([new Uint8Array([1])], { type: "image/png" })),
    getThumbnail: vi.fn(async () => new Blob([new Uint8Array([1])], { type: "image/jpeg" })),
  },
}));

const navigateSpy = vi.fn();
vi.mock("react-router", async (orig) => {
  const actual = (await orig()) as Record<string, unknown>;
  return { ...actual, useNavigate: () => navigateSpy };
});

// jsdom lacks IntersectionObserver; stub it (no auto-callbacks).
class IO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal("IntersectionObserver", IO as unknown as typeof IntersectionObserver);

beforeEach(async () => {
  _resetDbForTesting();
  vi.clearAllMocks();
  localStorage.clear();
  useReaderStore.setState({ scrollMode: "paged", view: "translated", fitMode: "actual", zoomPct: 100 });
  vi.stubGlobal("URL", { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() });
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver);

  const db = await libraryDb();
  await db.put("chapters", {
    id: "c1", seriesId: "s1", number: 3, pageIds: ["a", "b", "c"],
    createdAt: new Date(), updatedAt: new Date(),
  });
  for (let i = 0; i < 3; i++) {
    const id = ["a", "b", "c"][i];
    await db.put("pages", {
      id, chapterId: "c1", serverPageId: id, sortOrder: i,
      originalBlob: new Blob([new Uint8Array([i])], { type: "image/png" }),
    });
  }
});

function renderAt(pageId: string) {
  return render(
    <MemoryRouter initialEntries={[`/reader/${pageId}`]}>
      <Routes>
        <Route path="/reader/:pageId" element={<ReaderView />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("ReaderView", () => {
  it("loads the chapter and shows the entry page in the counter", async () => {
    renderAt("b");
    fireEvent.pointerMove(window, { clientY: 5 });
    await waitFor(() => expect(screen.getByText("2 / 3")).toBeInTheDocument());
  });

  it("Escape exits via navigate(-1)", async () => {
    renderAt("a");
    await waitFor(() => { try { expect(screen.getByText(/1 \/ 3/)).toBeInTheDocument(); } catch { /* optional */ } });
    fireEvent.keyDown(window, { key: "Escape" });
    expect(navigateSpy).toHaveBeenCalledWith(-1);
  });

  it("paged: ArrowRight advances the page counter", async () => {
    renderAt("a");
    fireEvent.pointerMove(window, { clientY: 5 });
    await waitFor(() => expect(screen.getByText("1 / 3")).toBeInTheDocument());
    fireEvent.keyDown(window, { key: "ArrowRight" });
    await waitFor(() => expect(screen.getByText("2 / 3")).toBeInTheDocument());
  });

  it("reveals the bottom cluster (options) when pointer nears the bottom edge", async () => {
    renderAt("a");
    fireEvent.pointerMove(window, { clientY: window.innerHeight - 5 });
    await waitFor(() => expect(screen.getByLabelText(/zoom percentage/i)).toBeVisible());
  });
});
