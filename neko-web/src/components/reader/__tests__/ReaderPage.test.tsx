import "@testing-library/jest-dom";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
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

  it("calls onNaturalSize with the image's natural dimensions on load", async () => {
    const { useReaderImage } = await import("../../../hooks/useReaderImage");
    (useReaderImage as ReturnType<typeof vi.fn>).mockReturnValue({ url: "blob:x", untranslated: false });
    const onNaturalSize = vi.fn();
    render(<ReaderPage page={page} view="translated" active displayWidth={500} onNaturalSize={onNaturalSize} />);
    const img = screen.getByRole("img");
    // jsdom reports 0 for naturalWidth/Height; override so the assertion is meaningful.
    Object.defineProperty(img, "naturalWidth", { value: 800, configurable: true });
    Object.defineProperty(img, "naturalHeight", { value: 1200, configurable: true });
    fireEvent.load(img);
    expect(onNaturalSize).toHaveBeenCalledWith({ width: 800, height: 1200 });
  });

  it("does not show the untranslated badge when untranslated is false", async () => {
    const { useReaderImage } = await import("../../../hooks/useReaderImage");
    (useReaderImage as ReturnType<typeof vi.fn>).mockReturnValue({ url: "blob:x", untranslated: false });
    render(<ReaderPage page={page} view="translated" active displayWidth={500} />);
    expect(screen.queryByText(/untranslated/i)).not.toBeInTheDocument();
  });
});
