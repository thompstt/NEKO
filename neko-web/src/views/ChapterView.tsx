/**
 * ChapterView — open one chapter and see all pages as a contact-sheet grid.
 * Sub-toolbar shows chapter aggregate progress (PipelineStamps · sm).
 *
 * New route: `/chapter/:chapterId`. The old app went Library → Workspace
 * directly; the Reader's Desk theme inserts this intermediate page-grid step.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { api } from "../api/client";
import type { PipelineStage } from "../api/types";
import { useToastStore } from "../stores/toastStore";
import { EventStream } from "../api/eventStream";
import type { ServerEvent } from "../api/types";
import DeskHeader from "../components/shared/DeskHeader";
import InkButton from "../components/shared/InkButton";
import PageTile from "../components/library/PageTile";
import ExportDialog from "../components/overlays/ExportDialog";
import {
  DeletePageConfirmDialog,
  EditChapterDialog,
  DeleteChapterConfirmDialog,
  type ChapterEditPatch,
} from "../components/library/LibraryDialogs";
import { libraryApi } from "../api/libraryClient";
import { invalidateLibrary } from "../queryClient";
import { useLibrary, chapterById, pagesOf, EMPTY_TREE, type PageRef } from "../hooks/useLibrary";
import { useDownloadStore } from "../stores/downloadStore";
import { useShallow } from "zustand/react/shallow";

interface PageDetail extends PageRef {
  completedStages: PipelineStage[];
}

export default function ChapterView() {
  const { chapterId } = useParams<{ chapterId: string }>();
  const navigate = useNavigate();
  const toast = useToastStore((s) => s.show);
  const { data: tree = EMPTY_TREE, refetch } = useLibrary();
  const chapter = chapterId ? chapterById(tree, chapterId) : undefined;
  const seriesName = chapter
    ? tree.series.find((s) => s.id === chapter.seriesId)?.name ?? ""
    : "";
  const [pages, setPages] = useState<PageDetail[]>([]);
  const [uploading, setUploading] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [editChapterOpen, setEditChapterOpen] = useState(false);
  const [confirmDeleteChapterOpen, setConfirmDeleteChapterOpen] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<{ pageId: string; pageNumber: number } | null>(null);
  const [selectMode, setSelectMode] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [batchRunning, setBatchRunning] = useState(false);
  const [batchDone, setBatchDone] = useState<Set<string>>(new Set());
  const [batchTotal, setBatchTotal] = useState(0);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const batchIds = useRef<Set<string>>(new Set());
  const dl = useDownloadStore(
    useShallow((s) => ({
      status: s.status,
      chapterId: s.chapterId,
      done: s.done,
      total: s.total,
      failedIndices: s.failedIndices,
      cancel: s.cancel,
      retryFailed: s.retryFailed,
      reset: s.reset,
    })),
  );
  const dlActive = dl.chapterId === chapterId && dl.status !== "idle";

  // Re-fetch per-page stage details whenever the chapter's page list changes.
  const pageRefs = chapter ? pagesOf(chapter) : [];
  const pageKey = pageRefs.map((p) => p.pageId).join(",");
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const detailed = await Promise.all(
        pageRefs.map(async (p) => {
          try {
            const detail = await api.getPage(p.pageId);
            return { ...p, completedStages: detail.completedStages as PipelineStage[] };
          } catch {
            return { ...p, completedStages: [] as PipelineStage[] };
          }
        }),
      );
      if (!cancelled) setPages(detailed);
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pageKey]);

  const refresh = useCallback(async () => {
    await refetch();
  }, [refetch]);

  // While a download targets this chapter, re-query as pages land (debounced).
  useEffect(() => {
    if (dl.chapterId !== chapterId || dl.status === "idle") return;
    const id = setTimeout(() => refresh(), 300);
    return () => clearTimeout(id);
  }, [dl.done, dl.status, dl.chapterId, chapterId, refresh]);

  const handleFiles = useCallback(async (files: File[]) => {
    if (!chapterId || files.length === 0) return;
    setUploading(true);
    try {
      for (const file of files) {
        try {
          const result = await api.uploadPage(file);
          await libraryApi.addChapterPage(chapterId, { pageId: result.pageId });
        } catch (err) {
          toast(`Upload failed for ${file.name}: ${(err as Error).message}`, "error");
        }
      }
      await refresh();
    } finally {
      setUploading(false);
    }
  }, [chapterId, refresh, toast]);

  const onDrop = useCallback(async (e: React.DragEvent) => {
    e.preventDefault();
    const files = Array.from(e.dataTransfer.files).filter((f) => f.type.startsWith("image/"));
    await handleFiles(files);
  }, [handleFiles]);

  const onFileInput = useCallback(async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files ? Array.from(e.target.files) : [];
    await handleFiles(files);
    e.target.value = "";
  }, [handleFiles]);

  const openFirstPage = useCallback(() => {
    const first = pages[0];
    if (first) navigate(`/workspace/${first.pageId}`);
  }, [pages, navigate]);

  const handleDeletePage = useCallback(async () => {
    if (!pendingDelete || !chapterId) return;
    try {
      await libraryApi.removeChapterPage(chapterId, pendingDelete.pageId);
      toast(`Deleted page ${pendingDelete.pageNumber}`, "info");
    } catch (err) {
      toast(`Delete failed: ${(err as Error).message}`, "error");
    } finally {
      setPendingDelete(null);
      await refresh();
    }
  }, [pendingDelete, chapterId, refresh, toast]);

  const handleEditChapter = useCallback(async (patch: ChapterEditPatch) => {
    if (!chapter) return;
    try {
      await libraryApi.updateChapter(chapter.id, patch);
    } catch (err) {
      toast(`Failed to save chapter: ${(err as Error).message}`, "error");
    }
    await refresh();
  }, [chapter, refresh, toast]);

  const handleDeleteChapter = useCallback(async () => {
    if (!chapter) return;
    try {
      await libraryApi.deleteChapter(chapter.id);
      toast(`Deleted chapter ${chapter.number}`, "info");
      invalidateLibrary();
      navigate("/");
    } catch (err) {
      toast(`Failed to delete chapter: ${(err as Error).message}`, "error");
      setConfirmDeleteChapterOpen(false);
      setEditChapterOpen(false);
    }
  }, [chapter, navigate, toast]);

  const togglePage = useCallback((pageId: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(pageId)) next.delete(pageId);
      else next.add(pageId);
      return next;
    });
  }, []);

  const selectAll = useCallback(() => {
    setSelected(new Set(pages.map((p) => p.pageId)));
  }, [pages]);

  const selectNone = useCallback(() => {
    setSelected(new Set());
  }, []);

  const runSelected = useCallback(async () => {
    const ids = selected.size > 0
      ? [...selected]
      : pages.map((p) => p.pageId);
    if (ids.length === 0) return;
    setBatchTotal(ids.length);
    batchIds.current = new Set(ids);
    setBatchRunning(true);
    setBatchDone(new Set());
    try {
      await api.runBatch(ids);
    } catch (err) {
      toast(`Batch run failed: ${(err as Error).message}`, "error");
    } finally {
      setBatchRunning(false);
      setSelectMode(false);
      setSelected(new Set());
      await refresh();
    }
  }, [selected, toast, refresh]);

  const cancelBatch = useCallback(async () => {
    try {
      await api.cancelBatch();
      toast("Batch cancelled", "info");
    } catch { /* ignore */ }
  }, [toast]);

  useEffect(() => {
    if (!batchRunning) return;
    const es = new EventStream();
    es.onEvent = (event: ServerEvent) => {
      if (event.type === "stage_completed" && event.stage === "render" && "pageId" in event && batchIds.current.has(event.pageId)) {
        setBatchDone((prev) => new Set([...prev, event.pageId]));
      }
    };
    es.connect();
    return () => es.disconnect();
  }, [batchRunning]);

  if (!chapter) return null;

  const completedCount = pages.filter((p) => p.completedStages.length === 5).length;
  const inFlightCount = pages.filter((p) => p.completedStages.length > 0 && p.completedStages.length < 5).length;

  return (
    <div
      className="bg-desk h-full flex flex-col font-sans text-ink"
      onDragOver={(e) => e.preventDefault()}
      onDrop={onDrop}
    >
      <DeskHeader
        section="Library"
        crumbs={[
          { label: seriesName, to: "/" },
          { label: `Chapter ${chapter.number}${chapter.title ? ` — ${chapter.title}` : ""}`, italic: true },
        ]}
        right={null}
      />

      <input
        ref={fileInputRef}
        type="file"
        accept="image/*"
        multiple
        className="hidden"
        onChange={onFileInput}
      />

      <div className="px-10 pt-5 pb-4 border-b border-ink-3/15 flex items-end justify-between gap-6">
        <div className="min-w-0">
          <h1 className="font-serif text-[28px] font-semibold m-0 flex items-baseline gap-3">
            <span>
              Chapter {chapter.number}{" "}
              <span className="italic font-normal text-ink-2">{chapter.title ? `— ${chapter.title}` : ""}</span>
            </span>
            <button
              onClick={() => setEditChapterOpen(true)}
              className="bg-transparent border-0 font-serif italic text-[12px] text-ink-3 cursor-pointer hover:text-ink"
            >
              edit
            </button>
          </h1>
          <div className="font-serif italic text-ink-2 text-[13px] mt-1.5">
            {pages.length} pages · {completedCount} translated · {inFlightCount} in flight
          </div>
        </div>

        <div className="flex items-center gap-3">
          <InkButton variant="ghost" small onClick={() => fileInputRef.current?.click()}>
            {uploading ? "Uploading..." : "Upload pages"}
          </InkButton>
          <InkButton
            variant="ghost"
            small
            onClick={() => { setSelectMode((m) => !m); setSelected(new Set()); }}
          >
            {selectMode ? "Cancel select" : "Run pages"}
          </InkButton>
          <InkButton variant="ghost" small onClick={() => setExportOpen(true)}>
            Export
          </InkButton>
          <InkButton variant="primary" onClick={openFirstPage}>Open workspace</InkButton>
        </div>
      </div>

      {dlActive && (
        <div className="px-10 py-2 bg-cream border-b border-ink-3/20 flex items-center justify-between">
          {dl.status === "running" ? (
            <>
              <span className="font-serif italic text-[13px] text-ink-2">
                Downloading {dl.done}/{dl.total} pages…
              </span>
              <InkButton variant="ghost" small onClick={() => dl.cancel()}>
                Cancel
              </InkButton>
            </>
          ) : dl.failedIndices.length > 0 ? (
            <>
              <span className="font-serif italic text-[13px] text-hanko-dk">
                {dl.failedIndices.length} page{dl.failedIndices.length === 1 ? "" : "s"} failed
              </span>
              <InkButton
                variant="ghost"
                small
                onClick={() => dl.retryFailed().then(() => refresh())}
              >
                Retry
              </InkButton>
            </>
          ) : (
            <>
              <span className="font-serif italic text-[13px] text-ink-2">
                Download complete · {dl.total} pages
              </span>
              <InkButton variant="ghost" small onClick={() => dl.reset()}>
                Dismiss
              </InkButton>
            </>
          )}
        </div>
      )}

      <main className="px-10 pt-6 pb-15 overflow-auto flex-1">
        <div className="grid gap-6" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(170px, 1fr))" }}>
          {pages.map((p) => (
            <PageTile
              key={p.pageId}
              pageId={p.pageId}
              pageNumber={p.sortOrder + 1}
              completedStages={p.completedStages}
              onDelete={selectMode ? undefined : (pageId, pageNumber) => setPendingDelete({ pageId, pageNumber })}
              selectable={selectMode}
              selected={selected.has(p.pageId)}
              onToggle={togglePage}
            />
          ))}
          <UploadTile uploading={uploading} onClick={() => fileInputRef.current?.click()} />
        </div>
      </main>

      {selectMode && (
        <div className="sticky bottom-0 bg-page border-t border-ink-3/20 px-10 py-3 flex items-center justify-between z-10">
          <div className="flex items-center gap-4">
            <button
              onClick={selected.size === pages.length ? selectNone : selectAll}
              className="bg-transparent border-0 font-serif italic text-[12px] text-hanko-dk hover:text-hanko cursor-pointer"
            >
              {selected.size === pages.length ? "Deselect all" : "Select all"}
            </button>
            <span className="font-serif italic text-[12px] text-ink-3">
              {selected.size} page{selected.size === 1 ? "" : "s"} selected
            </span>
          </div>
          <div className="flex items-center gap-3">
            {batchRunning ? (
              <>
                <span className="font-serif italic text-[12px] text-ink-2">
                  Running {batchDone.size}/{batchTotal} pages...
                </span>
                <InkButton variant="ghost" small onClick={cancelBatch}>
                  Cancel
                </InkButton>
              </>
            ) : (
              <InkButton
                variant="primary"
                onClick={runSelected}
              >
                {selected.size === 0
                  ? `Run all ${pages.length} pages`
                  : `Run ${selected.size} page${selected.size === 1 ? "" : "s"}`}
              </InkButton>
            )}
          </div>
        </div>
      )}

      <ExportDialog
        open={exportOpen}
        chapterId={chapter.id}
        seriesName={seriesName}
        chapterNumber={chapter.number}
        chapterTitle={chapter.title ?? undefined}
        pages={pages.map((p) => ({
          pageId: p.pageId,
          number: p.sortOrder + 1,
          done: p.completedStages.length === 5,
        }))}
        defaultDestination={`~/Downloads/${seriesName || "neko"}_ch${String(chapter.number).padStart(2, "0")}`}
        onClose={() => setExportOpen(false)}
      />

      <DeletePageConfirmDialog
        open={pendingDelete != null}
        pageNumber={pendingDelete?.pageNumber ?? null}
        onClose={() => setPendingDelete(null)}
        onConfirm={handleDeletePage}
      />
      <EditChapterDialog
        open={editChapterOpen && !confirmDeleteChapterOpen}
        chapter={{ ...chapter, title: chapter.title ?? undefined }}
        onClose={() => setEditChapterOpen(false)}
        onSubmit={handleEditChapter}
        onRequestDelete={() => setConfirmDeleteChapterOpen(true)}
      />
      <DeleteChapterConfirmDialog
        open={confirmDeleteChapterOpen}
        chapter={{ ...chapter, title: chapter.title ?? undefined }}
        pageCount={pages.length}
        onClose={() => setConfirmDeleteChapterOpen(false)}
        onConfirm={handleDeleteChapter}
      />
    </div>
  );
}

function UploadTile({ uploading, onClick }: { uploading: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      disabled={uploading}
      className="aspect-[2/3] border-[1.5px] border-dashed border-ink-3/40 rounded-[2px] flex flex-col items-center justify-center gap-2 text-ink-3 cursor-pointer bg-transparent hover:bg-cream transition-colors disabled:cursor-wait"
    >
      <span className="font-serif italic text-[28px] leading-none text-ink-2">↑</span>
      <span className="font-serif italic text-[12px]">{uploading ? "uploading…" : "drop pages"}</span>
      <span className="font-serif italic text-[10px] text-ink-4">or click to upload</span>
    </button>
  );
}
