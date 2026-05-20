import { create } from "zustand";
import type { PipelineStage } from "../api/types";

type StageVersions = Record<PipelineStage, number>;

const emptyVersions = (): StageVersions => ({
  detect: 0, ocr: 0, translate: 0, inpaint: 0, render: 0,
});

interface PipelineState {
  completedStages: Set<PipelineStage>;
  runningStage: PipelineStage | null;
  loadingModel: string | null;
  error: string | null;
  // Bumped each time a stage completes. Effects that fetch a stage's artifact
  // can depend on this to refetch on re-runs (not just first completion).
  stageVersions: StageVersions;
  // 0..1 for the currently-running stage; null when unknown or idle.
  stageProgress: number | null;

  setCompletedStages: (stages: string[]) => void;
  startStage: (stage: PipelineStage) => void;
  completeStage: (stage: PipelineStage) => void;
  setLoadingModel: (model: string | null) => void;
  setError: (error: string | null) => void;
  setStageProgress: (v: number | null) => void;
  reset: () => void;
  getInitialState: () => typeof initialState;
}

const initialState = {
  completedStages: new Set<PipelineStage>(),
  runningStage: null as PipelineStage | null,
  loadingModel: null as string | null,
  error: null as string | null,
  stageVersions: emptyVersions(),
  stageProgress: null as number | null,
};

export const usePipelineStore = create<PipelineState>()((set) => ({
  ...initialState,

  setCompletedStages: (stages) =>
    set({ completedStages: new Set(stages as PipelineStage[]) }),

  startStage: (stage) => set({ runningStage: stage, error: null }),

  completeStage: (stage) =>
    set((s) => ({
      completedStages: new Set([...s.completedStages, stage]),
      runningStage: s.runningStage === stage ? null : s.runningStage,
      loadingModel: null,
      stageProgress: s.runningStage === stage ? null : s.stageProgress,
      stageVersions: { ...s.stageVersions, [stage]: s.stageVersions[stage] + 1 },
    })),

  setLoadingModel: (model) => set({ loadingModel: model }),
  setError: (error) => set({ error, runningStage: null, loadingModel: null }),
  setStageProgress: (v) => set({ stageProgress: v }),
  reset: () => set({ ...initialState, completedStages: new Set(), stageVersions: emptyVersions() }),

  getInitialState: () => ({
    ...initialState,
    completedStages: new Set<PipelineStage>(),
    stageVersions: emptyVersions(),
  }),
}));
