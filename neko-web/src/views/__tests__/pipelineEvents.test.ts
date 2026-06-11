import { describe, it, expect, beforeEach, vi } from "vitest";
import { makePipelineEventHandler } from "../pipelineEvents";
import { usePipelineStore } from "../../stores/pipelineStore";

beforeEach(() => {
  usePipelineStore.setState(usePipelineStore.getInitialState());
});

describe("pipeline SSE event handler — provider-load resume", () => {
  it("resumes the waiting stage when its provider finishes loading", () => {
    // We POSTed /translate, the server returned 202 and is loading the
    // provider in the background. The stage is "running" and we recorded the
    // model we're waiting on.
    usePipelineStore.getState().startStage("translate");
    usePipelineStore.getState().setLoadingModel("gemini-translate");

    const dispatchStage = vi.fn();
    const handle = makePipelineEventHandler({
      pageId: "page-1",
      toast: vi.fn(),
      dispatchStage,
    });

    handle({ type: "model_loaded", stage: "translate", provider: "gemini-translate" });

    expect(dispatchStage).toHaveBeenCalledWith("translate");
    expect(usePipelineStore.getState().loadingModel).toBeNull();
  });

  it("ignores model_loaded for a stage that is not being awaited", () => {
    // e.g. a provider preloaded from the config UI while the workspace is idle.
    const dispatchStage = vi.fn();
    const handle = makePipelineEventHandler({
      pageId: "page-1",
      toast: vi.fn(),
      dispatchStage,
    });

    handle({ type: "model_loaded", stage: "translate", provider: "gemini-translate" });

    expect(dispatchStage).not.toHaveBeenCalled();
  });
});

describe("pipeline SSE event handler — failures unstick the UI", () => {
  it("surfaces a model_load_error for the awaited stage and clears running state", () => {
    usePipelineStore.getState().startStage("translate");
    usePipelineStore.getState().setLoadingModel("gemini-translate");

    const toast = vi.fn();
    const handle = makePipelineEventHandler({
      pageId: "page-1",
      toast,
      dispatchStage: vi.fn(),
    });

    handle({
      type: "model_load_error",
      stage: "translate",
      provider: "gemini-translate",
      error: "no credentials",
    });

    expect(usePipelineStore.getState().error).toBe("no credentials");
    expect(usePipelineStore.getState().runningStage).toBeNull();
    expect(toast).toHaveBeenCalled();
  });

  it("surfaces a stage_error for the current page and clears running state", () => {
    usePipelineStore.getState().startStage("translate");

    const toast = vi.fn();
    const handle = makePipelineEventHandler({
      pageId: "page-1",
      toast,
      dispatchStage: vi.fn(),
    });

    handle({
      type: "stage_error",
      pageId: "page-1",
      stage: "translate",
      error: "invalid JSON from model",
    });

    expect(usePipelineStore.getState().error).toBe("invalid JSON from model");
    expect(usePipelineStore.getState().runningStage).toBeNull();
    expect(toast).toHaveBeenCalled();
  });
});
