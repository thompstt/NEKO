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

describe("api.getSecrets", () => {
  it("returns boolean key status", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ deepl_api_key: true, google_api_key: false }),
    });
    const result = await api.getSecrets();
    expect(result).toEqual({ deeplApiKey: true, googleApiKey: false });
  });
});

describe("api.updateSecrets", () => {
  it("sends key update and returns new status", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ deepl_api_key: true, google_api_key: true }),
    });
    const result = await api.updateSecrets({ googleApiKey: "key123" });
    expect(result).toEqual({ deeplApiKey: true, googleApiKey: true });
    const [, opts] = mockFetch.mock.calls[0];
    expect(opts.method).toBe("PUT");
    const body = JSON.parse(opts.body);
    expect(body.google_api_key).toBe("key123");
  });

  it("clears a key by sending empty string", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ deepl_api_key: false, google_api_key: true }),
    });
    await api.updateSecrets({ deeplApiKey: "" });
    const [, opts] = mockFetch.mock.calls[0];
    const body = JSON.parse(opts.body);
    expect(body.deepl_api_key).toBe("");
  });
});

describe("api.getOriginalImage / api.getThumbnail", () => {
  it("getOriginalImage hits /pages/{id}/image and returns a blob", async () => {
    const expected = new Blob([new Uint8Array([1, 2, 3])], { type: "image/png" });
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      blob: async () => expected,
    });
    const blob = await api.getOriginalImage("abc");
    expect(blob).toBe(expected);
    expect(mockFetch).toHaveBeenCalledWith("/api/pages/abc/image", expect.any(Object));
  });

  it("getThumbnail hits /pages/{id}/thumbnail and returns a blob", async () => {
    const expected = new Blob([new Uint8Array([0xff, 0xd8, 0xff])], { type: "image/jpeg" });
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      blob: async () => expected,
    });
    const blob = await api.getThumbnail("abc");
    expect(blob).toBe(expected);
    expect(mockFetch).toHaveBeenCalledWith("/api/pages/abc/thumbnail", expect.any(Object));
  });
});
