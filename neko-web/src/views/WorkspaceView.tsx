/**
 * WorkspaceView — the central editing screen.
 *
 * Replaces the existing `src/views/WorkspaceView.tsx` (dark theme). All state
 * machinery (zustand stores, SSE event handlers, region persistence, undo/redo)
 * is unchanged — only the layout/skin changes. Three columns:
 *
 *    | PageStrip | Canvas | RightRail (one of) Transcript / RegionInspector
 *    | (108px)   | (1fr)  | DetectionTuningPanel / PipelineRunningPanel       |
 *    |           |        | (380px default, 420px when RegionInspector open)  |
 *
 * The right rail's identity is driven by store state:
 *   - regionPinned + selectedRegionIndex → RegionInspector
 *   - runningStage                       → PipelineRunningPanel
 *   - detectionTuningOpen                → DetectionTuningPanel
 *   - else                               → TranscriptPanel
 *
 * A StickyInspector floats over the canvas when a region is selected but
 * not yet pinned.
 */

import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { libraryDb } from "../db/libraryDb";
import { deletePageCascade } from "../util/deletePageCascade";
import { DeletePageConfirmDialog, ResetPageConfirmDialog } from "../components/library/LibraryDialogs";
import { usePipelineStore } from "../stores/pipelineStore";
import { useWorkspaceStore } from "../stores/workspaceStore";
import { useEditorStore } from "../stores/editorStore";
import { EventStream } from "../api/eventStream";
import type { ServerEvent, PipelineStage, TextRegion, DetectionResponse, OcrResponse, TranslationResponse } from "../api/types";
import { useToastStore } from "../stores/toastStore";
import { useReconciliation } from "../hooks/useReconciliation";
import { STAGE_DEFS } from "../util/stageDef";

import DeskHeader from "../components/shared/DeskHeader";
import PageStrip from "../components/workspace/PageStrip";
import Canvas from "../components/workspace/Canvas";
import TranscriptPanel from "../components/workspace/TranscriptPanel";
import RegionInspector from "../components/workspace/RegionInspector";
import DetectionTuningPanel from "../components/workspace/DetectionTuningPanel";
import PipelineRunningPanel from "../components/workspace/PipelineRunningPanel";
import StickyInspector from "../components/workspace/StickyInspector";
import RegionMarkLayer from "../components/workspace/RegionMarkLayer";
import { useRegionScreenRect } from "../components/workspace/projection";
import CanvasToolStrip from "../components/workspace/CanvasToolStrip";
import DisconnectBanner from "../components/overlays/DisconnectBanner";

export default function WorkspaceView() {
  const { pageId: pageIdParam } = useParams<{ pageId: string }>();
  const pageId = pageIdParam ?? "";

  // ---- existing wiring (compressed; copy verbatim from old WorkspaceView) ----
  const setPageId = useWorkspaceStore((s) => s.setPageId);
  const setCompletedStages = usePipelineStore((s) => s.setCompletedStages);
  const reset = usePipelineStore((s) => s.reset);

  const editorDirty = useEditorStore((s) => s.dirty);
  const editorClearDirty = useEditorStore((s) => s.clearDirty);

  const selectedIdx = useWorkspaceStore((s) => s.selectedRegionIndex);
  const selectRegion = useWorkspaceStore((s) => s.selectRegion);
  const regionPinned = useWorkspaceStore((s) => s.regionPinned);
  const setRegionPinned = useWorkspaceStore((s) => s.setRegionPinned);
  const detectionTuningOpen = useWorkspaceStore((s) => s.detectionTuningOpen);

  const completed = usePipelineStore((s) => s.completedStages);
  const runningStage = usePipelineStore((s) => s.runningStage);
  const loadingModel = usePipelineStore((s) => s.loadingModel);
  const stageProgress = usePipelineStore((s) => s.stageProgress);
  const detectVersion = usePipelineStore((s) => s.stageVersions.detect);

  const [regions, setRegions] = useState<TextRegion[]>([]);
  const [chapterId, setChapterId] = useState<string | null>(null);
  const [pageSortOrder, setPageSortOrder] = useState<number>(0);
  const [ocrData, setOcrData] = useState<OcrResponse | undefined>();
  const [translationData, setTranslationData] = useState<TranslationResponse | undefined>();
  const [imageSize, setImageSize] = useState<{ width: number; height: number } | null>(null);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [stripRefreshTick, setStripRefreshTick] = useState(0);
  const [pendingDelete, setPendingDelete] = useState<{ pageId: string; pageNumber: number } | null>(null);
  const [resetOpen, setResetOpen] = useState(false);

  const toast = useToastStore((s) => s.show);

  // Load regions on detect completion (lifted from existing code).
  const detectDone = completed.has("detect");
  useEffect(() => {
    if (!pageId || !detectDone) {
      setRegions([]);
      return;
    }
    let cancelled = false;
    api.getArtifactJson<DetectionResponse>(pageId, "detect").then((d) => {
      if (!cancelled) setRegions(d.regions);
    });
    return () => {
      cancelled = true;
    };
  }, [pageId, detectDone, detectVersion]);

  // OCR + translation data for the panels. Clears on page switch (stages not
  // yet complete for the new page) and on stage rerun. Cancellation guards
  // prevent a late-resolving fetch for the previous page from clobbering state.
  useEffect(() => {
    if (!pageId) {
      setOcrData(undefined);
      setTranslationData(undefined);
      return;
    }
    let cancelled = false;
    if (completed.has("ocr")) {
      api.getArtifactJson<OcrResponse>(pageId, "ocr")
        .then((d) => { if (!cancelled) setOcrData(d); })
        .catch(() => {});
    } else {
      setOcrData(undefined);
    }
    if (completed.has("translate")) {
      api.getArtifactJson<TranslationResponse>(pageId, "translate")
        .then((d) => { if (!cancelled) setTranslationData(d); })
        .catch(() => {});
    } else {
      setTranslationData(undefined);
    }
    return () => { cancelled = true; };
  }, [pageId, completed]);

  const persistRegions = useCallback(async (next: TextRegion[]) => {
    setRegions(next);
    try { await api.updateRegions(pageId, next); }
    catch (err) { toast(`Failed to save regions: ${(err as Error).message}`, "error"); }
  }, [pageId, toast]);

  const { onReconnected } = useReconciliation(pageId);

  const { data: pageDetail } = useQuery({ queryKey: ["page", pageId], queryFn: () => api.getPage(pageId!), enabled: !!pageId });

  useEffect(() => {
    setPageId(pageId);
    return () => { setPageId(null); reset(); };
  }, [pageId, setPageId, reset]);

  useEffect(() => {
    if (pageDetail) setCompletedStages(pageDetail.completedStages);
  }, [pageDetail, setCompletedStages]);

  // Find chapter + sort order for the PageStrip and breadcrumb.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const db = await libraryDb();
      const rows = await db.getAllFromIndex("pages", "by-pageId", pageId);
      const m = rows[0];
      if (!cancelled && m) {
        setChapterId(m.chapterId);
        setPageSortOrder(m.sortOrder);
      }
    })();
    return () => { cancelled = true; };
  }, [pageId]);

  // SSE — unchanged from existing implementation. Wires up
  // stage_completed, model_loaded, model_load_error, stage_error.
  useEffect(() => {
    const es = new EventStream();
    es.onEvent = (event: ServerEvent) => {
      if (event.type === "stage_started" && "pageId" in event && event.pageId === pageId) {
        usePipelineStore.getState().startStage(event.stage as PipelineStage);
      }
      if (event.type === "stage_completed" && "pageId" in event && event.pageId === pageId) {
        usePipelineStore.getState().completeStage(event.stage as PipelineStage);
      }
      if (event.type === "stage_progress" && "pageId" in event && event.pageId === pageId) {
        const s = usePipelineStore.getState();
        if (s.runningStage == null) {
          s.startStage(event.stage as PipelineStage);
        }
        if (s.runningStage !== event.stage) return;
        s.setStageProgress({
          stage: event.stage as PipelineStage,
          fraction: event.progress,
          message: event.message,
        });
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
      }
      // ... (see existing WorkspaceView for the full body)
    };
    es.onConnected = () => onReconnected();
    es.connect();
    return () => es.disconnect();
  }, [pageId, onReconnected]);

  // Debounced edit sync (unchanged).
  useEffect(() => {
    if (!editorDirty) return;
    const t = setTimeout(() => {
      const state = useEditorStore.getState();
      api.patchEdits(pageId, {
        textOverrides: Object.values(state.overrides),
      }).then(editorClearDirty).catch(() => {});
    }, 3000);
    return () => clearTimeout(t);
  }, [pageId, editorDirty, editorClearDirty]);

  // -------- which right-rail panel? --------
  // RegionInspector / DetectionTuning take over the full rail when active;
  // otherwise the rail stacks Run progress (top) + Transcript (bottom).
  const showRegionInspector = regionPinned && selectedIdx != null && regions[selectedIdx];
  const showDetectionPanel = detectionTuningOpen && !showRegionInspector;
  const rightPanelWidth = showRegionInspector ? 420 : 380;

  const selectedRegion = selectedIdx != null ? regions[selectedIdx] : null;
  const anchorRect = useRegionScreenRect(selectedRegion, imageSize);

  const runStage = useCallback(async (stage: PipelineStage) => {
    if (!pageId) return;
    if (runningStage) return;
    const fn = {
      detect: api.detect, ocr: api.ocr, translate: api.translate,
      inpaint: api.inpaint, render: api.render,
    }[stage];
    usePipelineStore.getState().startStage(stage);
    try {
      const result = await fn(pageId);
      if (result.loading) {
        usePipelineStore.getState().setLoadingModel(result.model ?? null);
        // The SSE model_loaded handler will resume the stage; nothing else to do.
      } else {
        usePipelineStore.getState().completeStage(stage);
      }
    } catch (err) {
      // If runningStage is no longer ours (e.g. the run_cancelled SSE arrived
      // first and cleared it), this fetch error is the natural fallout of
      // cancellation — swallow it.
      if (usePipelineStore.getState().runningStage !== stage) return;
      const msg = (err as Error).message;
      usePipelineStore.getState().setError(msg);
      toast(`${stage} failed: ${msg}`, "error");
    }
  }, [pageId, runningStage, toast]);

  const [chapterProgress, setChapterProgress] = useState<{ done: number; total: number } | null>(null);

  const runAll = useCallback(async () => {
    if (!pageId || runningStage) return;
    const completed = usePipelineStore.getState().completedStages;
    const first = STAGE_DEFS.find((s) => !completed.has(s.id));
    if (first) usePipelineStore.getState().startStage(first.id);
    try {
      await api.runAll(pageId);
    } catch (err) {
      if (usePipelineStore.getState().runningStage == null) return;
      const msg = (err as Error).message;
      usePipelineStore.getState().setError(msg);
      toast(`run failed: ${msg}`, "error");
    }
  }, [pageId, runningStage, toast]);

  const runChapter = useCallback(async () => {
    if (!chapterId || runningStage) return;
    const db = await libraryDb();
    const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    pages.sort((a, b) => a.sortOrder - b.sortOrder);
    if (pages.length === 0) return;

    const first = STAGE_DEFS[0];
    usePipelineStore.getState().startStage(first.id);
    setChapterProgress({ done: 0, total: pages.length });

    for (let i = 0; i < pages.length; i++) {
      const pid = pages[i].serverPageId;
      setChapterProgress({ done: i, total: pages.length });
      if (pid === pageId) {
        // Current page — SSE events will drive the UI live.
        try { await api.runAll(pid); } catch { /* handled by SSE */ }
      } else {
        try { await api.runAll(pid); } catch { /* continue to next page */ }
      }
    }
    setChapterProgress(null);
    toast("Chapter complete", "info");
  }, [chapterId, pageId, runningStage, toast]);

  const handleResetPage = useCallback(async () => {
    if (!pageId) return;
    try {
      await api.resetArtifacts(pageId);
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (status !== 404) {
        toast(`Reset failed: ${(err as Error).message}`, "error");
        setResetOpen(false);
        return;
      }
    }
    usePipelineStore.getState().reset();
    useEditorStore.getState().reset();
    await queryClient.invalidateQueries({ queryKey: ["page", pageId] });
    setResetOpen(false);
    toast("Page reset", "info");
  }, [pageId, queryClient, toast]);

  const handleDeletePage = useCallback(async () => {
    if (!pendingDelete) return;
    const targetPageId = pendingDelete.pageId;
    const db = await libraryDb();
    const row = (await db.getAllFromIndex("pages", "by-pageId", targetPageId))[0];
    if (!row) {
      setPendingDelete(null);
      return;
    }
    const chapterRowsBefore = chapterId
      ? (await db.getAllFromIndex("pages", "by-chapter", chapterId)).sort((a, b) => a.sortOrder - b.sortOrder)
      : [];
    try {
      await deletePageCascade(row);
      toast(`Deleted page ${pendingDelete.pageNumber}`, "info");
    } catch (err) {
      toast(`Delete partially failed: ${(err as Error).message}`, "error");
    }
    setPendingDelete(null);

    if (targetPageId === pageId) {
      const idx = chapterRowsBefore.findIndex((p) => p.serverPageId === targetPageId);
      const next = chapterRowsBefore[idx + 1] ?? chapterRowsBefore[idx - 1];
      if (next) {
        navigate(`/workspace/${next.serverPageId}`);
      } else if (chapterId) {
        navigate(`/chapter/${chapterId}`);
      } else {
        navigate("/");
      }
      return;
    }

    setStripRefreshTick((t) => t + 1);
  }, [pendingDelete, pageId, chapterId, navigate, toast]);

  const cancelStage = useCallback(async () => {
    if (!pageId || !runningStage) return;
    try { await api.cancelRun(pageId); }
    catch { /* idempotent; SSE will follow */ }
    // Optimistic local clear in case the SSE is delayed. Safe to repeat — the
    // run_cancelled handler does the same.
    usePipelineStore.setState((s) => ({
      ...s,
      runningStage: null,
      loadingModel: null,
      stageProgress: null,
      error: null,
    }));
  }, [pageId, runningStage]);

  return (
    <div className="bg-desk h-full flex flex-col font-sans text-ink">
      <DeskHeader
        crumbs={[
          { label: `Chapter`, italic: true, to: chapterId ? `/chapter/${chapterId}` : undefined },
          { label: `p. ${String(pageSortOrder + 1).padStart(3, "0")}`, muted: true },
        ]}
      />

      <DisconnectBanner />

      <div className="flex flex-1 overflow-hidden min-h-0">
        <PageStrip
          chapterId={chapterId}
          currentPageId={pageId}
          refreshTick={stripRefreshTick}
          onDelete={(serverPageId, pageNumber) => setPendingDelete({ pageId: serverPageId, pageNumber })}
        />
        <main className="relative flex-1 overflow-hidden flex items-center justify-center">
          <Canvas
            pageId={pageId}
            regions={regions}
            onRegionSelect={(idx) => selectRegion(idx)}
            onRegionsChange={persistRegions}
            onImageLoad={setImageSize}
          >
            <RegionMarkLayer regions={regions} imageSize={imageSize} />
          </Canvas>
          <CanvasToolStrip />
          {selectedRegion && !regionPinned && (
            <StickyInspector
              region={selectedRegion}
              regionIndex={selectedIdx!}
              ocr={ocrData?.texts[selectedIdx!]}
              translation={translationData?.translations[selectedIdx!]}
              anchorRect={anchorRect}
              onPin={() => setRegionPinned(true)}
              onDelete={() => persistRegions(regions.filter((_, i) => i !== selectedIdx))}
            />
          )}
        </main>
        <aside
          className="flex flex-col overflow-hidden border-l border-ink-3/20"
          style={{ width: rightPanelWidth, flex: `0 0 ${rightPanelWidth}px` }}
        >
          {showRegionInspector ? (
            <RegionInspector
              region={selectedRegion!}
              regionIndex={selectedIdx!}
              total={regions.length}
              ocr={ocrData?.texts[selectedIdx!]}
              translation={translationData?.translations[selectedIdx!]}
              alternates={/* fetch from translation candidates endpoint */ []}
              completedStages={[...completed]}
              onPrev={() => selectRegion(Math.max(0, selectedIdx! - 1))}
              onNext={() => selectRegion(Math.min(regions.length - 1, selectedIdx! + 1))}
              onClose={() => setRegionPinned(false)}
              onUpdate={(r) => persistRegions(regions.map((cur, i) => i === selectedIdx ? r : cur))}
              onUpdateTranslation={(t) => useEditorStore.getState().setTranslationOverride(selectedIdx!, t)}
              onUpdateOcr={(t) => useEditorStore.getState().setOcrOverride(selectedIdx!, t)}
              onDelete={() => persistRegions(regions.filter((_, i) => i !== selectedIdx))}
              onSave={() => toast("Region saved", "success")}
            />
          ) : showDetectionPanel ? (
            <DetectionTuningPanel
              initialThreshold={0.5}
              initialMinSize={24}
              initialMaskDilation={6}
              initialTypes={["bubble", "caption", "sfx"]}
              regionCounts={{ bubble: 0, caption: 0, sfx: 0 }}
              onApply={async (next) => {
                await api.patchConfig({
                  detectionThreshold: next.threshold,
                  detectionMinSize: next.minSize,
                  detectionMaskDilation: next.maskDilation,
                });
                await api.runDetect(pageId);
              }}
            />
          ) : (
            <>
              <PipelineRunningPanel
                completedStages={[...completed]}
                runningStage={runningStage}
                loadingModel={loadingModel}
                stageProgress={stageProgress}
                regions={[/* fed from SSE region tick events; see HANDOFF */]}
                gpu="1/1"
                memory="2.1G"
                onStageClick={runStage}
                onRunAll={runAll}
                onRunChapter={runChapter}
                chapterProgress={chapterProgress}
                onCancel={cancelStage}
                onReset={() => setResetOpen(true)}
                canReset={runningStage == null}
              />
              <TranscriptPanel
                regions={regions}
                ocr={ocrData}
                translation={translationData}
                selectedIndex={selectedIdx}
                onSelect={(i) => selectRegion(i)}
              />
            </>
          )}
        </aside>
      </div>

      <DeletePageConfirmDialog
        open={pendingDelete != null}
        pageNumber={pendingDelete?.pageNumber ?? null}
        onClose={() => setPendingDelete(null)}
        onConfirm={handleDeletePage}
      />
      <ResetPageConfirmDialog
        open={resetOpen}
        pageNumber={pageSortOrder + 1}
        onClose={() => setResetOpen(false)}
        onConfirm={handleResetPage}
      />
    </div>
  );
}
