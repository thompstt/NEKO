import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { usePipelineStore } from "../stores/pipelineStore";
import { useWorkspaceStore } from "../stores/workspaceStore";
import { useEditorStore } from "../stores/editorStore";
import { loadAllFonts } from "../fonts";
import { EventStream } from "../api/eventStream";
import type { ServerEvent, PipelineStage, TextRegion, DetectionResponse } from "../api/types";
import { useToastStore } from "../stores/toastStore";
import PipelineToolbar from "../components/workspace/PipelineToolbar";
import PageListSidebar from "../components/workspace/PageListSidebar";
import Canvas from "../components/workspace/Canvas";
import DetectionTuningPanel from "../components/workspace/DetectionTuningPanel";
import RegionEditor from "../components/workspace/RegionEditor";
import LayerPanel from "../components/workspace/LayerPanel";
import { libraryDb } from "../db/libraryDb";
import { useReconciliation } from "../hooks/useReconciliation";

export default function WorkspaceView() {
  const { pageId } = useParams<{ pageId: string }>();
  const [chapterId, setChapterId] = useState<string | null>(null);
  const setPageId = useWorkspaceStore((s) => s.setPageId);
  const setCompletedStages = usePipelineStore((s) => s.setCompletedStages);
  const reset = usePipelineStore((s) => s.reset);
  const drawMode = useWorkspaceStore((s) => s.drawMode);
  const { toggleDrawMode, resetView } = useWorkspaceStore();

  const editorDirty = useEditorStore((s) => s.dirty);
  const editorClearDirty = useEditorStore((s) => s.clearDirty);
  const editorReset = useEditorStore((s) => s.reset);
  const editorLoadOverrides = useEditorStore((s) => s.loadOverrides);
  const undo = useEditorStore((s) => s.undo);
  const redo = useEditorStore((s) => s.redo);

  const selectedIdx = useWorkspaceStore((s) => s.selectedRegionIndex);
  const selectRegion = useWorkspaceStore((s) => s.selectRegion);
  const [regions, setRegions] = useState<TextRegion[]>([]);
  const toast = useToastStore((s) => s.show);

  const completed = usePipelineStore((s) => s.completedStages);
  const hasDetect = completed.has("detect");
  const detectVersion = usePipelineStore((s) => s.stageVersions.detect);

  // Load detect regions when the stage completes (lifted from Canvas so RegionEditor & Canvas share one source of truth).
  // Re-fetches on every detect re-run via detectVersion bump.
  useEffect(() => {
    if (!pageId || !hasDetect) {
      setRegions([]);
      return;
    }
    let cancelled = false;
    api.getArtifactJson<DetectionResponse>(pageId, "detect").then((d) => {
      if (!cancelled) setRegions(d.regions);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, [pageId, hasDetect, detectVersion]);

  // Update state + persist to server. Used by draw (Canvas) and delete/type-change (RegionEditor).
  const persistRegions = useCallback(async (next: TextRegion[]) => {
    setRegions(next);
    if (!pageId) return;
    try {
      await api.updateRegions(pageId, next);
    } catch (err) {
      toast(`Failed to save regions: ${(err as Error).message}`, "error");
    }
  }, [pageId, toast]);

  const stageFns: Record<string, (id: string) => Promise<{ loading: boolean; model?: string }>> = {
    detect: api.detect, ocr: api.ocr, translate: api.translate,
    inpaint: api.inpaint, render: api.render,
  };

  const retryStageRef = useRef<((stage: PipelineStage) => void) | null>(null);

  const retryStage = useCallback(async (stage: PipelineStage) => {
    if (!pageId) return;
    console.debug("[neko:pipeline] retrying stage", stage);
    try {
      const result = await stageFns[stage](pageId);
      if (result.loading) {
        console.debug("[neko:pipeline] still loading", result.model);
        usePipelineStore.getState().setLoadingModel(result.model ?? null);
        return;
      }
      console.debug("[neko:pipeline] stage complete", stage);
      usePipelineStore.getState().completeStage(stage);
    } catch (err) {
      console.debug("[neko:pipeline] stage error", stage, err);
      usePipelineStore.getState().setError((err as Error).message);
    }
  }, [pageId]);

  retryStageRef.current = retryStage;

  const { onReconnected } = useReconciliation(pageId);

  const { data: pageDetail } = useQuery({
    queryKey: ["page", pageId],
    queryFn: () => api.getPage(pageId!),
    enabled: !!pageId,
  });

  useEffect(() => {
    if (!pageId) return;
    setPageId(pageId);
    return () => { setPageId(null); reset(); };
  }, [pageId, setPageId, reset]);

  useEffect(() => {
    if (pageDetail) setCompletedStages(pageDetail.completedStages);
  }, [pageDetail, setCompletedStages]);

  // Find chapter for page sidebar
  useEffect(() => {
    if (!pageId) return;
    (async () => {
      const db = await libraryDb();
      const allPages = await db.getAll("pages");
      const match = allPages.find((p) => p.serverPageId === pageId);
      if (match) setChapterId(match.chapterId);
    })();
  }, [pageId]);

  // SSE for pipeline events
  useEffect(() => {
    if (!pageId) return;
    const es = new EventStream();
    es.onEvent = (event: ServerEvent) => {
      if (event.type === "stage_completed" && "pageId" in event && event.pageId === pageId) {
        usePipelineStore.getState().completeStage(event.stage as PipelineStage);
      }
      if (event.type === "model_loaded") {
        const store = usePipelineStore.getState();
        console.debug("[neko:pipeline] model_loaded event, runningStage:", store.runningStage);
        store.setLoadingModel(null);
        const pending = store.runningStage;
        if (pending) {
          retryStageRef.current?.(pending);
        } else {
          console.debug("[neko:pipeline] model_loaded but no pending stage");
        }
      }
      if (event.type === "model_load_error") {
        usePipelineStore.getState().setError(`Model load failed: ${"error" in event ? event.error : "unknown"}`);
      }
      if (event.type === "stage_error" && "pageId" in event && event.pageId === pageId) {
        usePipelineStore.getState().setError(`Stage failed: ${"error" in event ? event.error : "unknown"}`);
      }
    };
    es.onConnected = () => { onReconnected(); };
    es.connect();
    return () => es.disconnect();
  }, [pageId, onReconnected]);

  // Load all fonts on mount
  useEffect(() => { loadAllFonts(); }, []);

  // Load edits from server when page changes
  useEffect(() => {
    if (!pageId) return;
    api.getEdits(pageId).then((edits) => {
      editorLoadOverrides(edits.textOverrides);
    }).catch(() => {});
    return () => { editorReset(); };
  }, [pageId]);

  // Debounced sync of edits to server
  useEffect(() => {
    if (!pageId || !editorDirty) return;
    const timer = setTimeout(() => {
      const state = useEditorStore.getState();
      const overrides = Object.values(state.overrides);
      api.patchEdits(pageId, {
        textOverrides: overrides,
        layerVisibility: state.layers as Record<string, boolean>,
      }).then(() => editorClearDirty()).catch(() => {});
    }, 3000);
    return () => clearTimeout(timer);
  }, [pageId, editorDirty]);

  // Keyboard shortcuts for undo/redo
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "z") {
        e.preventDefault();
        if (e.shiftKey) {
          redo();
        } else {
          undo();
        }
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [undo, redo]);

  if (!pageId) return <div className="p-6 text-neutral-500">No page selected</div>;

  return (
    <div className="flex h-full flex-col">
      <PipelineToolbar pageId={pageId} chapterId={chapterId} />
      <div className="flex flex-1 overflow-hidden">
        <PageListSidebar currentPageId={pageId} chapterId={chapterId} />
        <div className="flex flex-1 flex-col overflow-hidden">
          <div className="flex items-center gap-2 border-b border-neutral-800 bg-neutral-900 px-3 py-1">
            <button className={`rounded px-2 py-1 text-xs ${drawMode ? "bg-blue-600" : "bg-neutral-700 hover:bg-neutral-600"}`}
              onClick={toggleDrawMode}>Draw</button>
            <button className="rounded bg-neutral-700 px-2 py-1 text-xs hover:bg-neutral-600"
              onClick={resetView}>Reset Zoom</button>
            <div className="ml-auto flex items-center gap-1 text-xs text-neutral-500">
              <span>Ctrl+Z</span> Undo
              <span className="ml-2">Ctrl+Shift+Z</span> Redo
            </div>
          </div>
          <div className="flex-1 overflow-hidden bg-neutral-800">
            <Canvas
              pageId={pageId}
              regions={regions}
              onRegionSelect={(idx) => useWorkspaceStore.getState().selectRegion(idx)}
              onRegionsChange={persistRegions}
            />
          </div>
        </div>
        <div className="w-64 shrink-0 overflow-y-auto border-l border-neutral-700 p-3 space-y-4">
          <LayerPanel />
          <div className="border-t border-neutral-700 pt-3">
            {selectedIdx != null && regions.length > 0 ? (
              <RegionEditor
                pageId={pageId}
                regionIndex={selectedIdx}
                regions={regions}
                onRegionsChange={persistRegions}
                onClose={() => selectRegion(null)}
              />
            ) : (
              <DetectionTuningPanel regions={regions} />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
