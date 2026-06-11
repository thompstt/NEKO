import "@testing-library/jest-dom";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import ReaderPagesBar from "../ReaderPagesBar";

vi.mock("../../shared/PageThumb", () => ({
  default: ({ pageId }: { pageId: string }) => <div data-testid={`thumb-${pageId}`} />,
}));

beforeEach(() => vi.clearAllMocks());

const pages = [
  { pageId: "a", sortOrder: 0, renderDone: true },
  { pageId: "b", sortOrder: 1, renderDone: true },
  { pageId: "c", sortOrder: 2, renderDone: false },
];

describe("ReaderPagesBar", () => {
  it("renders a thumb per page and jumps on thumb click", () => {
    const onJump = vi.fn();
    render(<ReaderPagesBar pages={pages} current={0} onJump={onJump} />);
    expect(screen.getByTestId("thumb-a")).toBeInTheDocument();
    expect(screen.getByTestId("thumb-c")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /go to page 3/i }));
    expect(onJump).toHaveBeenCalledWith(2);
  });

  it("jumps via the page-number input (1-based to 0-based, clamped)", () => {
    const onJump = vi.fn();
    render(<ReaderPagesBar pages={pages} current={0} onJump={onJump} />);
    const input = screen.getByLabelText(/jump to page/i) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "2" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onJump).toHaveBeenCalledWith(1);

    fireEvent.change(input, { target: { value: "99" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onJump).toHaveBeenLastCalledWith(2); // clamped to last index
  });

  it("clears the input after a jump is committed", () => {
    const onJump = vi.fn();
    render(<ReaderPagesBar pages={pages} current={0} onJump={onJump} />);
    const input = screen.getByLabelText(/jump to page/i) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "2" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(input.value).toBe("");
  });

  it("does not jump when Enter is pressed on an empty input", () => {
    const onJump = vi.fn();
    render(<ReaderPagesBar pages={pages} current={0} onJump={onJump} />);
    const input = screen.getByLabelText(/jump to page/i) as HTMLInputElement;
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onJump).not.toHaveBeenCalled();
  });
});
