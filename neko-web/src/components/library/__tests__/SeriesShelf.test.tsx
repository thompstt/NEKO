import { describe, it, expect, vi, beforeEach } from "vitest";
import "@testing-library/jest-dom";
import { render, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import SeriesShelf from "../SeriesShelf";
import type { ChapterRecord, SeriesRecord } from "../../../api/types";

const getPage = vi.fn();
vi.mock("../../../api/client", () => ({
  api: { getPage: (...a: unknown[]) => getPage(...a) },
}));

const series: SeriesRecord = {
  id: "s1",
  name: "Test Series",
  sourceLanguage: "ja",
  targetLanguage: "en",
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
};

const chapters: ChapterRecord[] = [
  {
    id: "c1",
    seriesId: "s1",
    number: 1,
    pages: [
      { pageId: "p1", galleryIndex: 0 },
      { pageId: "p2", galleryIndex: 1 },
    ],
    createdAt: "2026-01-01T00:00:00Z",
    updatedAt: "2026-01-01T00:00:00Z",
  },
];

function renderShelf(props: { onAddChapter?: () => void; onEditSeries?: () => void } = {}) {
  return render(
    <MemoryRouter>
      <SeriesShelf
        series={series}
        chapters={chapters}
        onAddChapter={props.onAddChapter ?? vi.fn()}
        onEditSeries={props.onEditSeries ?? vi.fn()}
      />
    </MemoryRouter>,
  );
}

describe("SeriesShelf", () => {
  beforeEach(() => {
    getPage.mockReset();
    getPage.mockResolvedValue({ completedStages: [] });
  });

  it("fans out api.getPage for each page on initial render", async () => {
    renderShelf();
    await waitFor(() => expect(getPage).toHaveBeenCalledTimes(2));
    expect(getPage).toHaveBeenCalledWith("p1");
    expect(getPage).toHaveBeenCalledWith("p2");
  });

  it("does NOT re-fire api.getPage when an unrelated prop changes but chapters reference is the same", async () => {
    const { rerender } = render(
      <MemoryRouter>
        <SeriesShelf
          series={series}
          chapters={chapters}
          onAddChapter={vi.fn()}
          onEditSeries={vi.fn()}
        />
      </MemoryRouter>,
    );
    await waitFor(() => expect(getPage).toHaveBeenCalledTimes(2));

    // Re-render with new function identity for onAddChapter — chapters ref unchanged
    rerender(
      <MemoryRouter>
        <SeriesShelf
          series={series}
          chapters={chapters}
          onAddChapter={vi.fn()}
          onEditSeries={vi.fn()}
        />
      </MemoryRouter>,
    );

    // Allow any microtasks to flush, then confirm call count did not increase
    await new Promise((r) => setTimeout(r, 0));
    expect(getPage).toHaveBeenCalledTimes(2);
  });
});
