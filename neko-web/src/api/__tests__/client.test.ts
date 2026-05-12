import { describe, it, expect, vi, beforeEach } from "vitest";

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

import { api, ApiError } from "../client";

beforeEach(() => {
  mockFetch.mockReset();
  localStorage.clear();
});

describe("api.health", () => {
  it("returns health response", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ status: "ok", version: "0.1.0" }),
    });
    const result = await api.health();
    expect(result).toEqual({ status: "ok", version: "0.1.0" });
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/health",
      expect.objectContaining({ method: "GET" }),
    );
  });
});

describe("api.uploadPage", () => {
  it("sends multipart form data", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 201,
      json: async () => ({ page_id: "abc", created_at: "2025-01-01T00:00:00" }),
    });
    const file = new File(["img"], "test.png", { type: "image/png" });
    const result = await api.uploadPage(file);
    expect(result.pageId).toBe("abc");
    const [, opts] = mockFetch.mock.calls[0];
    expect(opts.body).toBeInstanceOf(FormData);
  });
});

describe("api.detect (stage with 202 handling)", () => {
  it("returns loading result on 202", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 202,
      json: async () => ({ status: "loading", model: "rtdetr" }),
    });
    const result = await api.detect("page-1");
    expect(result.loading).toBe(true);
    if (result.loading) expect(result.model).toBe("rtdetr");
  });

  it("returns data on 200", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        regions: [{
          bounding_box: [0, 0, 1, 1],
          contour_points: [],
          region_type: "bubble",
          block_type: "text",
          confidence: 0.9,
          font_hints: null,
        }],
      }),
    });
    const result = await api.detect("page-1");
    expect(result.loading).toBe(false);
    if (!result.loading) {
      expect(result.data.regions).toHaveLength(1);
      expect(result.data.regions[0].regionType).toBe("bubble");
    }
  });
});

describe("api error handling", () => {
  it("throws ApiError on non-ok response", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: false,
      status: 404,
      json: async () => ({ detail: "Page not found" }),
    });
    await expect(api.getPage("missing")).rejects.toThrow(ApiError);
  });
});

describe("auth header", () => {
  it("includes bearer token when set", async () => {
    localStorage.setItem("authToken", "secret123");
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ status: "ok", version: "0.1.0" }),
    });
    await api.health();
    const [, opts] = mockFetch.mock.calls[0];
    expect(opts.headers.Authorization).toBe("Bearer secret123");
  });
});
