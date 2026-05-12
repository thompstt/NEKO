import { describe, it, expect, beforeEach } from "vitest";
import { usePipelineStore } from "../pipelineStore";

beforeEach(() => {
  usePipelineStore.setState(usePipelineStore.getInitialState());
});

describe("pipelineStore", () => {
  it("initializes with empty completed stages", () => {
    const state = usePipelineStore.getState();
    expect(state.completedStages).toEqual(new Set());
    expect(state.runningStage).toBeNull();
  });

  it("sets completed stages", () => {
    usePipelineStore.getState().setCompletedStages(["detect", "ocr"]);
    expect(usePipelineStore.getState().completedStages).toEqual(
      new Set(["detect", "ocr"]),
    );
  });

  it("marks a stage as running", () => {
    usePipelineStore.getState().startStage("detect");
    expect(usePipelineStore.getState().runningStage).toBe("detect");
  });

  it("completes a stage", () => {
    usePipelineStore.getState().startStage("detect");
    usePipelineStore.getState().completeStage("detect");
    expect(usePipelineStore.getState().runningStage).toBeNull();
    expect(usePipelineStore.getState().completedStages.has("detect")).toBe(true);
  });

  it("sets loading model", () => {
    usePipelineStore.getState().setLoadingModel("rtdetr");
    expect(usePipelineStore.getState().loadingModel).toBe("rtdetr");
  });

  it("sets error", () => {
    usePipelineStore.getState().setError("Something failed");
    expect(usePipelineStore.getState().error).toBe("Something failed");
  });

  it("resets state", () => {
    usePipelineStore.getState().setCompletedStages(["detect"]);
    usePipelineStore.getState().startStage("ocr");
    usePipelineStore.getState().reset();
    expect(usePipelineStore.getState().completedStages).toEqual(new Set());
    expect(usePipelineStore.getState().runningStage).toBeNull();
  });
});
