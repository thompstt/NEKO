import { create } from "zustand";
import type { PipelineStage } from "../api/types";

interface PipelineState {
  completedStages: Set<PipelineStage>;
  runningStage: PipelineStage | null;
  loadingModel: string | null;
  error: string | null;

  setCompletedStages: (stages: string[]) => void;
  startStage: (stage: PipelineStage) => void;
  completeStage: (stage: PipelineStage) => void;
  setLoadingModel: (model: string | null) => void;
  setError: (error: string | null) => void;
  reset: () => void;
  getInitialState: () => typeof initialState;
}

const initialState = {
  completedStages: new Set<PipelineStage>(),
  runningStage: null as PipelineStage | null,
  loadingModel: null as string | null,
  error: null as string | null,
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
    })),

  setLoadingModel: (model) => set({ loadingModel: model }),
  setError: (error) => set({ error, runningStage: null, loadingModel: null }),
  reset: () => set({ ...initialState, completedStages: new Set() }),

  getInitialState: () => ({ ...initialState, completedStages: new Set<PipelineStage>() }),
}));
