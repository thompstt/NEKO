import { useState, useCallback, useEffect } from "react";
import { api } from "../../api/client";
import { usePipelineStore } from "../../stores/pipelineStore";
import { useToastStore } from "../../stores/toastStore";
import { PIPELINE_STAGES, STAGE_DEPENDENCIES, type PipelineStage } from "../../api/types";
import ExportDialog, { type ExportPage } from "./ExportDialog";
import { libraryDb } from "../../db/libraryDb";

interface Props {
  pageId: string;
  chapterId: string | null;
}

const STAGE_COLORS: Record<PipelineStage, string> = {
  detect: "bg-purple-600 hover:bg-purple-700",
  ocr: "bg-sky-600 hover:bg-sky-700",
  translate: "bg-emerald-600 hover:bg-emerald-700",
  inpaint: "bg-amber-600 hover:bg-amber-700",
  render: "bg-rose-600 hover:bg-rose-700",
};

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const stageFns: Record<PipelineStage, (id: string) => Promise<{ loading: boolean; model?: string; data?: any }>> = {
  detect: api.detect,
  ocr: api.ocr,
  translate: api.translate,
  inpaint: api.inpaint,
  render: api.render,
};

export default function PipelineToolbar({ pageId, chapterId }: Props) {
  const completed = usePipelineStore((s) => s.completedStages);
  const running = usePipelineStore((s) => s.runningStage);
  const loadingModel = usePipelineStore((s) => s.loadingModel);
  const error = usePipelineStore((s) => s.error);
  const { startStage, completeStage, setLoadingModel, setError, setCompletedStages } = usePipelineStore();
  const toast = useToastStore((s) => s.show);

  const [showExportDialog, setShowExportDialog] = useState(false);
  const [exportPages, setExportPages] = useState<ExportPage[]>([]);
  const [seriesName, setSeriesName] = useState("");
  const [chapterNumber, setChapterNumber] = useState(0);

  useEffect(() => {
    if (!chapterId || !showExportDialog) return;
    (async () => {
      const db = await libraryDb();
      const chapter = await db.get("chapters", chapterId);
      if (!chapter) return;
      const series = await db.get("series", chapter.seriesId);
      setSeriesName(series?.name ?? "export");
      setChapterNumber(chapter.number);

      const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
      const details = await Promise.all(
        pages.map(async (p) => {
          try {
            const detail = await api.getPage(p.serverPageId);
            return { serverPageId: p.serverPageId, sortOrder: p.sortOrder, completedStages: detail.completedStages };
          } catch {
            return { serverPageId: p.serverPageId, sortOrder: p.sortOrder, completedStages: [] as string[] };
          }
        })
      );
      setExportPages(details);
    })();
  }, [chapterId, showExportDialog]);

  const runStage = useCallback(async (stage: PipelineStage) => {
    startStage(stage);
    try {
      const result = await stageFns[stage](pageId);
      if (result.loading) {
        setLoadingModel(result.model ?? null);
        return;
      }
      completeStage(stage);
    } catch (err) {
      setError((err as Error).message);
      toast((err as Error).message, "error");
    }
  }, [pageId, startStage, completeStage, setLoadingModel, setError, toast]);

  const runAll = useCallback(async () => {
    startStage("detect");
    try {
      const result = await api.runAll(pageId);
      setCompletedStages(result.completedStages);
      usePipelineStore.setState({ runningStage: null });
    } catch (err) {
      setError((err as Error).message);
      toast((err as Error).message, "error");
    }
  }, [pageId, startStage, setError, toast, setCompletedStages]);

  const handleExport = useCallback(async () => {
    try {
      const blob = await api.getArtifactBlob(pageId, "render");
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${pageId}-render.png`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast((err as Error).message, "error");
    }
  }, [pageId, toast]);

  const canRun = (stage: PipelineStage): boolean => {
    if (running) return false;
    const dep = STAGE_DEPENDENCIES[stage];
    return dep === null || completed.has(dep);
  };

  return (
    <div className="flex items-center gap-2 border-b border-neutral-700 bg-neutral-900 px-4 py-2">
      {PIPELINE_STAGES.map((stage) => {
        const isCompleted = completed.has(stage);
        const isRunning = running === stage;
        const isLoading = isRunning && loadingModel != null;

        return (
          <button
            key={stage}
            disabled={!canRun(stage) && !isRunning}
            onClick={() => runStage(stage)}
            className={`rounded px-3 py-1.5 text-xs font-medium transition-colors ${
              isRunning ? STAGE_COLORS[stage]
                : isCompleted ? "bg-neutral-700 text-neutral-400"
                : "bg-neutral-800 hover:bg-neutral-700"
            } disabled:cursor-not-allowed disabled:opacity-40`}
          >
            {isLoading ? `Loading ${loadingModel}...`
              : isRunning ? `${stage}...`
              : isCompleted ? `${stage} ✓`
              : stage}
          </button>
        );
      })}

      <div className="mx-2 h-4 w-px bg-neutral-700" />

      <button disabled={!!running} onClick={runAll}
        className="rounded bg-blue-600 px-3 py-1.5 text-xs font-medium hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-40">
        Run All
      </button>

      <button disabled={!completed.has("render")} onClick={handleExport}
        className="rounded bg-neutral-700 px-3 py-1.5 text-xs font-medium hover:bg-neutral-600 disabled:cursor-not-allowed disabled:opacity-40">
        Export PNG
      </button>

      <button
        disabled={!completed.has("translate")}
        onClick={async () => {
          try {
            const blob = await api.finalize(pageId);
            const url = URL.createObjectURL(blob);
            // Trigger render stage completion so canvas picks up the new render
            usePipelineStore.getState().completeStage("render");
            toast("Finalized with text overrides", "success");
            URL.revokeObjectURL(url);
          } catch (err) {
            toast((err as Error).message, "error");
          }
        }}
        className="rounded bg-green-700 px-3 py-1.5 text-xs font-medium hover:bg-green-800 disabled:cursor-not-allowed disabled:opacity-40"
      >
        Finalize
      </button>

      <button disabled={!chapterId} onClick={() => setShowExportDialog(true)}
        className="rounded bg-neutral-700 px-3 py-1.5 text-xs font-medium hover:bg-neutral-600 disabled:cursor-not-allowed disabled:opacity-40">
        Export Chapter
      </button>

      {showExportDialog && (
        <ExportDialog
          open={showExportDialog}
          onClose={() => setShowExportDialog(false)}
          pages={exportPages}
          seriesName={seriesName}
          chapterNumber={chapterNumber}
        />
      )}

      {error && <span className="ml-2 text-xs text-red-400">{error}</span>}
    </div>
  );
}
