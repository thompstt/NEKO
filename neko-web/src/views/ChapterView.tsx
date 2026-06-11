/**
 * ChapterView — open one chapter and see all pages as a contact-sheet grid.
 * Sub-toolbar shows chapter aggregate progress (PipelineStamps · sm).
 *
 * New route: `/chapter/:chapterId`. The old app went Library → Workspace
 * directly; the Reader's Desk theme inserts this intermediate page-grid step.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { libraryDb, type Chapter, type LibraryPage, type Page } from "../db/libraryDb";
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
import { deletePageCascade } from "../util/deletePageCascade";
import { makeThumbnail } from "../util/thumbnails";
import { useDownloadStore } from "../stores/downloadStore";
import { useShallow } from "zustand/react/shallow";

interface PageDetail extends Page {
  completedStages: PipelineStage[];
}

export default function ChapterView() {
  const { chapterId } = useParams<{ chapterId: string }>();
  const navigate = useNavigate();
  const toast = useToastStore((s) => s.show);
  const [chapter, setChapter] = useState<Chapter | null>(null);
  const [seriesName, setSeriesName] = useState<string>("");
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

  const refresh = useCallback(async () => {
    if (!chapterId) return;
    const db = await libraryDb();
    const ch = await db.get("chapters", chapterId);
    if (!ch) return;
    setChapter(ch);
    const series = await db.get("series", ch.seriesId);
    setSeriesName(series?.name ?? "");

    const list = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    list.sort((a, b) => a.sortOrder - b.sortOrder);
    const detailed = await Promise.all(
      list.map(async (p) => {
        try {
          const detail = await api.getPage(p.serverPageId);
          return { ...p, completedStages: detail.completedStages as PipelineStage[] };
        } catch {
          return { ...p, completedStages: [] as PipelineStage[] };
        }
      }),
    );
    setPages(detailed);
  }, [chapterId]);

  useEffect(() => { refresh(); }, [refresh]);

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
      const db = await libraryDb();
      const ch = await db.get("chapters", chapterId);
      if (!ch) return;
      const baseSortOrder = ch.pageIds.length;
      for (let i = 0; i < files.length; i++) {
        try {
          const result = await api.uploadPage(files[i]);
          let thumb: Blob | undefined;
          try { thumb = await makeThumbnail(files[i]); } catch { /* leave undefined */ }
          const row: LibraryPage = {
            id: crypto.randomUUID(),
            chapterId,
            serverPageId: result.pageId,
            originalBlob: files[i],
            thumbnailBlob: thumb,
            sortOrder: baseSortOrder + i,
          };
          await db.put("pages", row);
          ch.pageIds.push(result.pageId);
        } catch (err) {
          toast(`Upload failed for ${files[i].name}: ${(err as Error).message}`, "error");
        }
      }
      ch.updatedAt = new Date();
      await db.put("chapters", ch);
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
    if (first) navigate(`/workspace/${first.serverPageId}`);
  }, [pages, navigate]);

  const handleDeletePage = useCallback(async () => {
    if (!pendingDelete) return;
    const target = pages.find((p) => p.serverPageId === pendingDelete.pageId);
    if (!target) {
      setPendingDelete(null);
      return;
    }
    try {
      await deletePageCascade(target);
      toast(`Deleted page ${pendingDelete.pageNumber}`, "info");
    } catch (err) {
      toast(`Delete partially failed: ${(err as Error).message}`, "error");
    } finally {
      setPendingDelete(null);
      await refresh();
    }
  }, [pendingDelete, pages, refresh, toast]);

  const handleEditChapter = useCallback(async (patch: ChapterEditPatch) => {
    if (!chapter) return;
    const db = await libraryDb();
    await db.put("chapters", {
      ...chapter,
      number: patch.number,
      title: patch.title,
      updatedAt: new Date(),
    });
    await refresh();
  }, [chapter, refresh]);

  const handleDeleteChapter = useCallback(async () => {
    if (!chapter) return;
    const target = chapter;
    try {
      for (const p of pages) {
        try {
          await deletePageCascade(p, { skipChapterRewrite: true });
        } catch (err) {
          toast(`Failed to delete page ${p.sortOrder + 1}: ${(err as Error).message}`, "error");
        }
      }
      const db = await libraryDb();
      await db.delete("chapters", target.id);
      toast(`Deleted chapter ${target.number}`, "info");
      navigate("/");
    } catch (err) {
      toast(`Failed to delete chapter: ${(err as Error).message}`, "error");
      setConfirmDeleteChapterOpen(false);
      setEditChapterOpen(false);
    }
  }, [chapter, pages, navigate, toast]);

  const togglePage = useCallback((pageId: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(pageId)) next.delete(pageId);
      else next.add(pageId);
      return next;
    });
  }, []);

  const selectAll = useCallback(() => {
    setSelected(new Set(pages.map((p) => p.serverPageId)));
  }, [pages]);

  const selectNone = useCallback(() => {
    setSelected(new Set());
  }, []);

  const runSelected = useCallback(async () => {
    const ids = selected.size > 0
      ? [...selected]
      : pages.map((p) => p.serverPageId);
    if (ids.length === 0) return;
    setBatchTotal(ids.length);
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
      if (event.type === "stage_completed" && event.stage === "render" && "pageId" in event) {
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
              key={p.id}
              pageId={p.serverPageId}
              pageNumber={p.sortOrder + 1}
              completedStages={p.completedStages}
              onDelete={selectMode ? undefined : (pageId, pageNumber) => setPendingDelete({ pageId, pageNumber })}
              selectable={selectMode}
              selected={selected.has(p.serverPageId)}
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
        chapterTitle={chapter.title}
        pages={pages.map((p) => ({
          pageId: p.serverPageId,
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
        chapter={chapter}
        onClose={() => setEditChapterOpen(false)}
        onSubmit={handleEditChapter}
        onRequestDelete={() => setConfirmDeleteChapterOpen(true)}
      />
      <DeleteChapterConfirmDialog
        open={confirmDeleteChapterOpen}
        chapter={chapter}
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
