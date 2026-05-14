// neko-web/src/components/settings/__tests__/AddModelDialog.test.tsx
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import ModelsTab from "../ModelsTab";

// Mock EventStream so it doesn't try real SSE connections
vi.mock("../../../api/eventStream", () => {
  class EventStream {
    onEvent = () => {};
    onConnected = () => {};
    onDisconnected = () => {};
    connect() {}
    disconnect() {}
  }
  return { EventStream };
});

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

function makeListResponse() {
  return {
    ok: true,
    status: 200,
    json: async () => [],
  };
}

function wrapper({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  mockFetch.mockReset();
  localStorage.clear();
  // Default: listModels returns empty array
  mockFetch.mockResolvedValue(makeListResponse());
});

describe("AddModelDialog", () => {
  it("opens dialog when Add Model button is clicked", async () => {
    render(<ModelsTab />, { wrapper });

    const addBtn = screen.getByRole("button", { name: /add model/i });
    fireEvent.click(addBtn);

    expect(screen.getByPlaceholderText("org/model-name")).toBeTruthy();
  });

  it("disables submit when fields are empty", async () => {
    render(<ModelsTab />, { wrapper });

    fireEvent.click(screen.getByRole("button", { name: /add model/i }));

    const submitBtn = screen.getByRole("button", { name: /^add$/i });
    expect((submitBtn as HTMLButtonElement).disabled).toBe(true);
  });

  it("calls addModel API on submit", async () => {
    render(<ModelsTab />, { wrapper });

    fireEvent.click(screen.getByRole("button", { name: /add model/i }));

    fireEvent.change(screen.getByPlaceholderText("org/model-name"), {
      target: { value: "myorg/mymodel" },
    });
    fireEvent.change(screen.getByPlaceholderText("model.onnx"), {
      target: { value: "mymodel.onnx" },
    });

    // Mock the POST /api/config/models response
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        id: "model-1",
        repo_id: "myorg/mymodel",
        filename: "mymodel.onnx",
        stage: "translate",
        builtin: false,
        status: "not_downloaded",
        download_progress: null,
        extra_files: [],
      }),
    });

    const submitBtn = screen.getByRole("button", { name: /^add$/i });
    expect((submitBtn as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(submitBtn);

    await waitFor(() => {
      const postCall = mockFetch.mock.calls.find(
        ([url, opts]) =>
          typeof url === "string" &&
          url.includes("/api/config/models") &&
          opts?.method === "POST",
      );
      expect(postCall).toBeTruthy();
    });
  });
});
