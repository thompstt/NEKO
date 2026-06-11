/**
 * Routes server-sent pipeline events into the pipeline store.
 *
 * Extracted from WorkspaceView so the resume-on-model-loaded behaviour can be
 * unit-tested without mounting the whole view. The handler reads/writes the
 * real pipeline store; the side effects it cannot own (re-dispatching a stage,
 * toasting) are injected.
 */
import type { PipelineStage, ServerEvent } from "../api/types";
import type { ToastKind } from "../stores/toastStore";
import { usePipelineStore } from "../stores/pipelineStore";

export interface PipelineEventDeps {
  pageId: string;
  toast: (message: string, type?: ToastKind, detail?: string) => void;
  /**
   * Run a stage's API call without the runningStage guard — used to resume a
   * stage once the provider it was waiting on has finished loading.
   */
  dispatchStage: (stage: PipelineStage) => void;
}

export function makePipelineEventHandler(deps: PipelineEventDeps) {
  const { pageId, toast } = deps;

  return (event: ServerEvent): void => {
    const store = usePipelineStore.getState();

    if (event.type === "stage_started" && "pageId" in event && event.pageId === pageId) {
      // A stage began on this page — including runs we didn't initiate locally
      // (e.g. a batch run started elsewhere). Reflect it so progress can render.
      store.startStage(event.stage as PipelineStage);
      return;
    }

    if (event.type === "stage_completed" && "pageId" in event && event.pageId === pageId) {
      store.completeStage(event.stage as PipelineStage);
      return;
    }

    if (event.type === "stage_progress" && "pageId" in event && event.pageId === pageId) {
      // If nothing is running yet, adopt this stage — a remotely-initiated run
      // (batch) may emit progress before any local startStage. Otherwise drop
      // stale events from a different/prior invocation.
      if (store.runningStage == null) {
        store.startStage(event.stage as PipelineStage);
      }
      if (store.runningStage !== event.stage) return;
      store.setStageProgress({
        stage: event.stage as PipelineStage,
        fraction: event.progress,
        message: event.message,
      });
      return;
    }

    if (event.type === "run_cancelled" && "pageId" in event && event.pageId === pageId) {
      usePipelineStore.setState((s) => ({
        ...s,
        runningStage: null,
        loadingModel: null,
        stageProgress: null,
        error: null,
      }));
      toast("Run cancelled", "info");
      return;
    }

    if (event.type === "model_loaded") {
      // Only resume the stage we POSTed and are waiting on. The same event also
      // fires for startup preloads and config-UI loads, which must not trigger
      // a stage run.
      if (store.runningStage !== event.stage) return;
      store.setLoadingModel(null);
      deps.dispatchStage(event.stage as PipelineStage);
      return;
    }

    if (event.type === "model_load_error") {
      // A background load kicked off by a 202 failed. Without this the stage
      // would sit "running" forever waiting for a model_loaded that never comes.
      if (store.runningStage !== event.stage) return;
      store.setError(event.error);
      toast(`${event.stage} failed: ${event.error}`, "error");
      return;
    }

    if (event.type === "stage_error" && "pageId" in event && event.pageId === pageId) {
      store.setError(event.error);
      toast(`${event.stage} failed: ${event.error}`, "error");
      return;
    }
  };
}
