import "@testing-library/jest-dom";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import App from "../../App";

// Stub heavy views so we only assert routing resolves to ReaderView.
vi.mock("../../views/ReaderView", () => ({ default: () => <div data-testid="reader-view" /> }));
vi.mock("../../views/LibraryView", () => ({ default: () => <div /> }));
vi.mock("../../views/ChapterView", () => ({ default: () => <div /> }));
vi.mock("../../views/WorkspaceView", () => ({ default: () => <div /> }));
vi.mock("../../views/SettingsView", () => ({ default: () => <div /> }));

beforeEach(() => vi.clearAllMocks());

describe("reader route", () => {
  it("renders ReaderView at /reader/:pageId", () => {
    render(
      <MemoryRouter initialEntries={["/reader/abc"]}>
        <App />
      </MemoryRouter>,
    );
    expect(screen.getByTestId("reader-view")).toBeInTheDocument();
  });
});
