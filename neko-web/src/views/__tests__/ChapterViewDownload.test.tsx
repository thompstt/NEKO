import { describe, it, expect, vi, beforeEach } from "vitest";
import "@testing-library/jest-dom";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router";
import { QueryClientProvider } from "@tanstack/react-query";
import type { LibraryTree } from "../../api/types";
import { queryClient } from "../../queryClient";
import { useDownloadStore } from "../../stores/downloadStore";

const tree: LibraryTree = {
  series: [
    {
      id: "s1", name: "S", sourceLanguage: "ja", targetLanguage: "en",
      createdAt: "2026-01-01T00:00:00Z", updatedAt: "2026-01-01T00:00:00Z",
    },
  ],
  chapters: [
    {
      id: "ch1", seriesId: "s1", number: 1, pages: [],
      createdAt: "2026-01-01T00:00:00Z", updatedAt: "2026-01-01T00:00:00Z",
    },
  ],
};

vi.mock("../../api/client", () => ({
  api: { getPage: vi.fn(async () => ({ completedStages: [] })) },
}));

vi.mock("../../api/libraryClient", () => ({
  libraryApi: { getLibrary: vi.fn(async () => tree) },
}));

import ChapterView from "../ChapterView";

function renderAt() {
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/chapter/ch1"]}>
        <Routes>
          <Route path="/chapter/:chapterId" element={<ChapterView />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("ChapterView download banner", () => {
  beforeEach(() => {
    queryClient.clear();
    useDownloadStore.getState().reset();
  });

  it("shows a progress banner while a download targets this chapter", async () => {
    useDownloadStore.setState({
      status: "running", chapterId: "ch1", galleryId: 1, total: 42, done: 12, failedIndices: [],
    });
    renderAt();
    expect(await screen.findByText(/Downloading 12\/42/)).toBeInTheDocument();
  });

  it("shows a retry banner when settled with failures", async () => {
    useDownloadStore.setState({
      status: "settled", chapterId: "ch1", galleryId: 1, total: 42, done: 42, failedIndices: [3, 7],
    });
    renderAt();
    expect(await screen.findByText(/2 pages failed/)).toBeInTheDocument();
    expect(screen.getByText(/Retry/)).toBeInTheDocument();
  });

  it("shows no banner for a different chapter's download", async () => {
    useDownloadStore.setState({
      status: "running", chapterId: "other", galleryId: 1, total: 10, done: 1, failedIndices: [],
    });
    renderAt();
    // Banner text must not appear for this chapter.
    await screen.findByText(/0 pages/); // the normal chapter stats line renders
    expect(screen.queryByText(/Downloading/)).not.toBeInTheDocument();
  });

  it("shows a complete banner with dismiss button when settled with no failures", async () => {
    useDownloadStore.setState({
      status: "settled", chapterId: "ch1", galleryId: 1, total: 5, done: 5, failedIndices: [],
    });
    renderAt();
    expect(await screen.findByText(/Download complete/)).toBeInTheDocument();
    expect(screen.getByText(/Dismiss/)).toBeInTheDocument();
  });
});
