import { describe, it, expect, vi, beforeEach } from "vitest";

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

import { usePipelineStore } from "../../stores/pipelineStore";
import { reconcile } from "../useReconciliation";

beforeEach(() => {
  mockFetch.mockReset();
  localStorage.clear();
  usePipelineStore.getState().reset();
});

describe("reconcile", () => {
  it("updates completed stages when server has more than client", async () => {
    usePipelineStore.getState().setCompletedStages(["detect"]);

    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ page_id: "p1", created_at: "2025-01-01", completed_stages: ["detect", "ocr", "translate"] }),
    });

    const result = await reconcile("p1");
    expect(result.recovered).toBe(2);
    const stages = usePipelineStore.getState().completedStages;
    expect(stages.has("ocr")).toBe(true);
    expect(stages.has("translate")).toBe(true);
  });

  it("returns 0 recovered when client is already in sync", async () => {
    usePipelineStore.getState().setCompletedStages(["detect", "ocr"]);

    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ page_id: "p1", created_at: "2025-01-01", completed_stages: ["detect", "ocr"] }),
    });

    const result = await reconcile("p1");
    expect(result.recovered).toBe(0);
  });

  it("returns 0 recovered on fetch failure", async () => {
    mockFetch.mockRejectedValueOnce(new Error("network error"));

    const result = await reconcile("p1");
    expect(result.recovered).toBe(0);
  });
});
