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

describe("pipelineStore stageProgress", () => {
  beforeEach(() => {
    usePipelineStore.setState(usePipelineStore.getInitialState());
  });

  it("setStageProgress stores the {stage, fraction, message} object", () => {
    usePipelineStore.getState().setStageProgress({
      stage: "detect",
      fraction: 0.42,
      message: "detecting bubbles…",
    });
    expect(usePipelineStore.getState().stageProgress).toEqual({
      stage: "detect",
      fraction: 0.42,
      message: "detecting bubbles…",
    });
  });

  it("completeStage clears stageProgress when stages match", () => {
    usePipelineStore.getState().startStage("detect");
    usePipelineStore.getState().setStageProgress({
      stage: "detect",
      fraction: 0.5,
      message: "x",
    });
    usePipelineStore.getState().completeStage("detect");
    expect(usePipelineStore.getState().stageProgress).toBeNull();
  });
});
