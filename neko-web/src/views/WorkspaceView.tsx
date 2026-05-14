import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { usePipelineStore } from "../stores/pipelineStore";
import { useWorkspaceStore } from "../stores/workspaceStore";
import { EventStream } from "../api/eventStream";
import type { ServerEvent, PipelineStage, TextRegion } from "../api/types";
import PipelineToolbar from "../components/workspace/PipelineToolbar";
import PageListSidebar from "../components/workspace/PageListSidebar";
import Canvas from "../components/workspace/Canvas";
import DetectionTuningPanel from "../components/workspace/DetectionTuningPanel";
import RegionEditor from "../components/workspace/RegionEditor";
import { libraryDb } from "../db/libraryDb";
import { useReconciliation } from "../hooks/useReconciliation";

export default function WorkspaceView() {
  const { pageId } = useParams<{ pageId: string }>();
  const [chapterId, setChapterId] = useState<string | null>(null);
  const setPageId = useWorkspaceStore((s) => s.setPageId);
  const setCompletedStages = usePipelineStore((s) => s.setCompletedStages);
  const reset = usePipelineStore((s) => s.reset);
  const drawMode = useWorkspaceStore((s) => s.drawMode);
  const showMask = useWorkspaceStore((s) => s.showMask);
  const showOriginal = useWorkspaceStore((s) => s.showOriginal);
  const { toggleDrawMode, toggleMask, toggleOriginal, resetView } = useWorkspaceStore();

  const selectedIdx = useWorkspaceStore((s) => s.selectedRegionIndex);
  const selectRegion = useWorkspaceStore((s) => s.selectRegion);
  const [regions, setRegions] = useState<TextRegion[]>([]);

  const stageFns: Record<string, (id: string) => Promise<{ loading: boolean; model?: string }>> = {
    detect: api.detect, ocr: api.ocr, translate: api.translate,
    inpaint: api.inpaint, render: api.render,
  };

  const retryStageRef = useRef<((stage: PipelineStage) => void) | null>(null);

  const retryStage = useCallback(async (stage: PipelineStage) => {
    if (!pageId) return;
    try {
      const result = await stageFns[stage](pageId);
      if (result.loading) {
        usePipelineStore.getState().setLoadingModel(result.model ?? null);
        return;
      }
      usePipelineStore.getState().completeStage(stage);
    } catch (err) {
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
        store.setLoadingModel(null);
        const pending = store.runningStage;
        if (pending) {
          retryStageRef.current?.(pending);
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
            <button className={`rounded px-2 py-1 text-xs ${showMask ? "bg-red-600" : "bg-neutral-700 hover:bg-neutral-600"}`}
              onClick={toggleMask}>Mask</button>
            <button className={`rounded px-2 py-1 text-xs ${showOriginal ? "bg-neutral-700" : "bg-green-600"}`}
              onClick={toggleOriginal}>{showOriginal ? "Original" : "Processed"}</button>
            <button className="rounded bg-neutral-700 px-2 py-1 text-xs hover:bg-neutral-600"
              onClick={resetView}>Reset Zoom</button>
          </div>
          <div className="flex-1 overflow-hidden bg-neutral-950">
            <Canvas
              pageId={pageId}
              onRegionSelect={(idx) => useWorkspaceStore.getState().selectRegion(idx)}
              onRegionsChange={setRegions}
            />
          </div>
        </div>
        <div className="w-64 shrink-0 overflow-y-auto border-l border-neutral-700 p-3">
          {selectedIdx != null && regions.length > 0 ? (
            <RegionEditor
              pageId={pageId}
              regionIndex={selectedIdx}
              regions={regions}
              onRegionsChange={setRegions}
              onClose={() => selectRegion(null)}
            />
          ) : (
            <DetectionTuningPanel
              regions={regions}
              onFilter={() => {}}
            />
          )}
        </div>
      </div>
    </div>
  );
}
