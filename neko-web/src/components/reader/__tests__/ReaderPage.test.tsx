import "@testing-library/jest-dom";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import ReaderPage from "../ReaderPage";

vi.mock("../../../hooks/useReaderImage", () => ({
  useReaderImage: vi.fn(),
}));

beforeEach(() => vi.clearAllMocks());

const page = { pageId: "srv1", sortOrder: 0, renderDone: true };

describe("ReaderPage", () => {
  it("shows a placeholder when inactive / no url", async () => {
    const { useReaderImage } = await import("../../../hooks/useReaderImage");
    (useReaderImage as ReturnType<typeof vi.fn>).mockReturnValue({ url: null, untranslated: false });
    render(<ReaderPage page={page} view="translated" active={false} displayWidth={500} />);
    expect(screen.getByTestId("reader-page-placeholder")).toBeInTheDocument();
  });

  it("renders the image and an untranslated badge when flagged", async () => {
    const { useReaderImage } = await import("../../../hooks/useReaderImage");
    (useReaderImage as ReturnType<typeof vi.fn>).mockReturnValue({ url: "blob:x", untranslated: true });
    render(<ReaderPage page={page} view="translated" active displayWidth={500} />);
    expect(screen.getByRole("img")).toHaveAttribute("src", "blob:x");
    expect(screen.getByText(/untranslated/i)).toBeInTheDocument();
  });
});
