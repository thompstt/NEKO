// neko-web/src/components/settings/__tests__/TranslationTab.test.tsx
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import TranslationTab from "../TranslationTab";

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

function makeSecretsResponse(deeplApiKey: boolean, googleApiKey: boolean) {
  return {
    ok: true,
    status: 200,
    json: async () => ({
      deepl_api_key: deeplApiKey,
      google_api_key: googleApiKey,
    }),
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
});

describe("TranslationTab", () => {
  it("shows Set badge when key is configured", async () => {
    mockFetch.mockResolvedValue(makeSecretsResponse(true, false));

    render(<TranslationTab />, { wrapper });

    await waitFor(() => {
      expect(screen.getByText("Set")).toBeTruthy();
    });
    expect(screen.getByText("Not set")).toBeTruthy();
  });

  it("calls updateSecrets with key on save", async () => {
    // First call: GET secrets (both false)
    mockFetch.mockResolvedValueOnce(makeSecretsResponse(false, false));
    // Second call: PUT secrets (save)
    mockFetch.mockResolvedValueOnce(makeSecretsResponse(true, false));
    // Third call: GET secrets (invalidate refetch)
    mockFetch.mockResolvedValue(makeSecretsResponse(true, false));

    render(<TranslationTab />, { wrapper });

    // Wait for the component to load
    await waitFor(() => {
      expect(screen.getAllByText("Not set")).toHaveLength(2);
    });

    // Fill DeepL input (first password input)
    const inputs = screen.getAllByPlaceholderText("Enter API key...");
    fireEvent.change(inputs[0], { target: { value: "test-deepl-key" } });

    // Click first Save button
    const saveButtons = screen.getAllByRole("button", { name: /save/i });
    fireEvent.click(saveButtons[0]);

    await waitFor(() => {
      const putCall = mockFetch.mock.calls.find(
        ([url, opts]) =>
          typeof url === "string" &&
          url.includes("/api/config/secrets") &&
          opts?.method === "PUT",
      );
      expect(putCall).toBeTruthy();
      const body = JSON.parse(putCall![1].body as string);
      expect(body.deepl_api_key).toBe("test-deepl-key");
    });
  });

  it("calls updateSecrets with empty string on clear", async () => {
    // First call: GET secrets (deepl set)
    mockFetch.mockResolvedValueOnce(makeSecretsResponse(true, false));
    // Second call: PUT secrets (clear)
    mockFetch.mockResolvedValueOnce(makeSecretsResponse(false, false));
    // Third call: GET secrets (invalidate refetch)
    mockFetch.mockResolvedValue(makeSecretsResponse(false, false));

    render(<TranslationTab />, { wrapper });

    // Wait for the component to load and show Set badge
    await waitFor(() => {
      expect(screen.getByText("Set")).toBeTruthy();
    });

    // Click first Clear button (DeepL)
    const clearButtons = screen.getAllByRole("button", { name: /clear/i });
    fireEvent.click(clearButtons[0]);

    await waitFor(() => {
      const putCall = mockFetch.mock.calls.find(
        ([url, opts]) =>
          typeof url === "string" &&
          url.includes("/api/config/secrets") &&
          opts?.method === "PUT",
      );
      expect(putCall).toBeTruthy();
      const body = JSON.parse(putCall![1].body as string);
      expect(body.deepl_api_key).toBe("");
    });
  });
});
