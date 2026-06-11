import "@testing-library/jest-dom";
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import PipelineRunningPanel from "../PipelineRunningPanel";

const noop = () => {};

describe("PipelineRunningPanel stage_progress rendering", () => {
  it("renders bar and message on the detect row when stageProgress.stage = detect", () => {
    render(
      <PipelineRunningPanel
        completedStages={[]}
        runningStage="detect"
        loadingModel={null}
        stageProgress={{ stage: "detect", fraction: 0.42, message: "detecting bubbles…" }}
        regions={[]}
        onStageClick={noop}
        onRunAll={noop}
        onRunChapter={noop}
        onCancel={noop}
        onReset={noop}
        canReset={true}
      />,
    );

    expect(screen.getByText("detecting bubbles…")).toBeInTheDocument();
  });

  it("only renders the message once even with multiple rows", () => {
    render(
      <PipelineRunningPanel
        completedStages={[]}
        runningStage="detect"
        loadingModel={null}
        stageProgress={{ stage: "detect", fraction: 0.5, message: "x" }}
        regions={[]}
        onStageClick={noop}
        onRunAll={noop}
        onRunChapter={noop}
        onCancel={noop}
        onReset={noop}
        canReset={true}
      />,
    );

    // The message "x" should appear exactly once (only on the detect row).
    const matches = screen.queryAllByText("x");
    expect(matches).toHaveLength(1);
  });
});
