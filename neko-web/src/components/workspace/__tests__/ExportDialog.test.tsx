import { describe, it, expect, vi, beforeEach } from "vitest";
import "@testing-library/jest-dom";

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

import { render, screen } from "@testing-library/react";
import ExportDialog from "../ExportDialog";

beforeEach(() => {
  mockFetch.mockReset();
  localStorage.clear();
});

const mockPages = [
  { serverPageId: "p1", sortOrder: 0, completedStages: ["detect", "ocr", "translate", "inpaint", "render"] },
  { serverPageId: "p2", sortOrder: 1, completedStages: ["detect", "ocr"] },
  { serverPageId: "p3", sortOrder: 2, completedStages: ["detect", "ocr", "translate", "inpaint", "render"] },
];

describe("ExportDialog", () => {
  it("shows page checkboxes and disables unrendered pages", () => {
    render(
      <ExportDialog open={true} onClose={() => {}} pages={mockPages} seriesName="My Series" chapterNumber={1} />
    );
    const checkboxes = screen.getAllByRole("checkbox");
    expect(checkboxes).toHaveLength(3);
    expect(checkboxes[0]).toBeChecked();
    expect((checkboxes[1] as HTMLInputElement).disabled).toBe(true);
    expect(checkboxes[2]).toBeChecked();
  });

  it("disables export button when no pages selected", () => {
    render(
      <ExportDialog open={true} onClose={() => {}} pages={[{ serverPageId: "p1", sortOrder: 0, completedStages: ["detect"] }]} seriesName="My Series" chapterNumber={1} />
    );
    const exportBtn = screen.getByText("Export");
    expect((exportBtn as HTMLButtonElement).disabled).toBe(true);
  });

  it("renders format selector with CBZ and PDF options", () => {
    render(
      <ExportDialog open={true} onClose={() => {}} pages={mockPages} seriesName="My Series" chapterNumber={1} />
    );
    expect(screen.getByLabelText("CBZ")).toBeInTheDocument();
    expect(screen.getByLabelText("PDF")).toBeInTheDocument();
  });

  it("does not render when open is false", () => {
    const { container } = render(
      <ExportDialog open={false} onClose={() => {}} pages={mockPages} seriesName="My Series" chapterNumber={1} />
    );
    expect(container.innerHTML).toBe("");
  });
});
