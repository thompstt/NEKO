import "@testing-library/jest-dom";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import ReaderHeader from "../ReaderHeader";

describe("ReaderHeader", () => {
  it("shows title and 1-based page counter, and fires onExit", () => {
    const onExit = vi.fn();
    render(<ReaderHeader title="Chapter 3" current={11} total={40} visible onExit={onExit} />);
    expect(screen.getByText("Chapter 3")).toBeInTheDocument();
    expect(screen.getByText("12 / 40")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /exit reader/i }));
    expect(onExit).toHaveBeenCalled();
  });

  it("is hidden (translated off-screen) when visible is false", () => {
    const { container } = render(
      <ReaderHeader title="Ch 1" current={0} total={5} visible={false} onExit={() => {}} />,
    );
    expect(container.firstChild).toHaveClass("-translate-y-full");
  });
});
