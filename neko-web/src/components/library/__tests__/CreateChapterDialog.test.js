import { jsx as _jsx } from "react/jsx-runtime";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import "@testing-library/jest-dom";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { CreateChapterDialog } from "../LibraryDialogs";
const resolveGallery = vi.fn();
vi.mock("../../../api/client", () => ({
    api: { resolveGallery: (...a) => resolveGallery(...a) },
}));
describe("CreateChapterDialog source URL", () => {
    beforeEach(() => { vi.useFakeTimers(); resolveGallery.mockReset(); });
    afterEach(() => { vi.useRealTimers(); });
    function setup() {
        const onSubmit = vi.fn();
        const onClose = vi.fn();
        render(_jsx(CreateChapterDialog, { open: true, onClose: onClose, onSubmit: onSubmit }));
        return { onSubmit, onClose };
    }
    it("shows a gallery preview after a valid URL is entered", async () => {
        resolveGallery.mockResolvedValue({
            galleryId: 1234567, title: "My Gallery", titleJapanese: null,
            language: "japanese", pageCount: 42,
        });
        setup();
        fireEvent.change(screen.getByPlaceholderText(/source url/i), {
            target: { value: "https://hitomi.la/reader/1234567.html" },
        });
        await vi.advanceTimersByTimeAsync(600);
        await waitFor(() => expect(screen.getByText(/My Gallery/)).toBeInTheDocument());
        expect(screen.getByText(/42 pages/)).toBeInTheDocument();
    });
    it("pre-fills the title from the gallery when title is empty", async () => {
        resolveGallery.mockResolvedValue({
            galleryId: 1, title: "Auto Title", titleJapanese: null, language: null, pageCount: 3,
        });
        setup();
        fireEvent.change(screen.getByPlaceholderText(/source url/i), {
            target: { value: "1" },
        });
        await vi.advanceTimersByTimeAsync(600);
        await waitFor(() => expect(screen.getByPlaceholderText(/title/i)).toHaveValue("Auto Title"));
    });
    it("shows an inline error when resolve fails", async () => {
        resolveGallery.mockRejectedValue(Object.assign(new Error("bad"), { status: 400 }));
        setup();
        fireEvent.change(screen.getByPlaceholderText(/source url/i), {
            target: { value: "garbage" },
        });
        await vi.advanceTimersByTimeAsync(600);
        await waitFor(() => expect(screen.getByText(/couldn't read that link/i)).toBeInTheDocument());
    });
    it("submits gallery info alongside number/title when resolved", async () => {
        resolveGallery.mockResolvedValue({
            galleryId: 1234567, title: "G", titleJapanese: null, language: null, pageCount: 5,
        });
        const { onSubmit } = setup();
        fireEvent.change(screen.getByPlaceholderText(/source url/i), {
            target: { value: "1234567" },
        });
        await vi.advanceTimersByTimeAsync(600);
        await waitFor(() => expect(screen.getByText(/5 pages/)).toBeInTheDocument());
        fireEvent.click(screen.getByText("create"));
        expect(onSubmit).toHaveBeenCalledWith(1, "G", { galleryId: 1234567, pageCount: 5 });
    });
});
