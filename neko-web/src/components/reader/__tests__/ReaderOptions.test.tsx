import "@testing-library/jest-dom";
import { describe, it, expect, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import ReaderOptions from "../ReaderOptions";
import { useReaderStore } from "../../../stores/readerStore";

beforeEach(() => {
  localStorage.clear();
  useReaderStore.setState({ scrollMode: "continuous", view: "translated", fitMode: "fit-height", zoomPct: 100 });
});

describe("ReaderOptions", () => {
  it("toggles scroll mode", () => {
    render(<ReaderOptions />);
    fireEvent.click(screen.getByRole("button", { name: /paged/i }));
    expect(useReaderStore.getState().scrollMode).toBe("paged");
  });

  it("toggles view to original", () => {
    render(<ReaderOptions />);
    fireEvent.click(screen.getByRole("button", { name: /original/i }));
    expect(useReaderStore.getState().view).toBe("original");
  });

  it("sets fit mode and switches to actual when zoom is committed", () => {
    render(<ReaderOptions />);
    fireEvent.click(screen.getByRole("button", { name: /fit width/i }));
    expect(useReaderStore.getState().fitMode).toBe("fit-width");

    const input = screen.getByLabelText(/zoom/i) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "250" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(useReaderStore.getState().zoomPct).toBe(250);
    expect(useReaderStore.getState().fitMode).toBe("actual");
  });

  it("clamps an out-of-range zoom entry on commit", () => {
    render(<ReaderOptions />);
    const input = screen.getByLabelText(/zoom/i) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "5000" } });
    fireEvent.blur(input);
    expect(useReaderStore.getState().zoomPct).toBe(800);
  });

  it("restores the previous zoom when the input is cleared and blurred", () => {
    render(<ReaderOptions />);
    const input = screen.getByLabelText(/zoom/i) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "" } });
    fireEvent.blur(input);
    expect(input.value).toBe("100");
    expect(useReaderStore.getState().zoomPct).toBe(100);
  });
});
