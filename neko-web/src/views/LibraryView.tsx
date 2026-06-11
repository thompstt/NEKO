/**
 * LibraryView — the top-level "On the desk" screen.
 *
 * Replaces `src/views/LibraryView.tsx` from the dark theme. Renders:
 *   - DeskHeader with a search box and "+ new series" CTA
 *   - intro title + aggregate stats row
 *   - a stack of SeriesShelf components (one per series)
 *   - CreateSeriesDialog (existing component) when the CTA is clicked
 *
 * The data path is unchanged from the existing app: IndexedDB via `libraryDb`
 * for series/chapter metadata, server queries for per-page progress.
 */

import { useEffect, useState, useCallback } from "react";
import { libraryDb, type Series } from "../db/libraryDb";
import { api } from "../api/client";
import DeskHeader from "../components/shared/DeskHeader";
import InkButton from "../components/shared/InkButton";
import SeriesShelf from "../components/library/SeriesShelf";
import {
  CreateSeriesDialog,
  CreateChapterDialog,
  EditSeriesDialog,
  DeleteSeriesConfirmDialog,
  type SeriesEditPatch,
} from "../components/library/LibraryDialogs";
import { useToastStore } from "../stores/toastStore";
import { useNavigate } from "react-router";
import { useDownloadStore } from "../stores/downloadStore";
import type { GallerySubmitInfo } from "../components/library/LibraryDialogs";

export default function LibraryView() {
  const [series, setSeries] = useState<Series[]>([]);
  const [showNewSeries, setShowNewSeries] = useState(false);
  const [pendingChapterSeriesId, setPendingChapterSeriesId] = useState<string | null>(null);
  const [editingSeries, setEditingSeries] = useState<Series | null>(null);
  const [deletingSeries, setDeletingSeries] = useState<Series | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const toast = useToastStore((s) => s.show);
  const navigate = useNavigate();

  const refresh = useCallback(() => setRefreshKey((k) => k + 1), []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const db = await libraryDb();
      const list = await db.getAll("series");
      list.sort((a, b) => +b.updatedAt - +a.updatedAt);
      if (!cancelled) setSeries(list);
    })();
    return () => { cancelled = true; };
  }, [refreshKey]);

  const handleCreateSeries = async (name: string, author?: string) => {
    const db = await libraryDb();
    const s: Series = {
      id: crypto.randomUUID(),
      name,
      author,
      sourceLanguage: "ja",
      targetLanguage: "en",
      createdAt: new Date(),
      updatedAt: new Date(),
    };
    await db.put("series", s);
    refresh();
  };

  const handleEditSeries = async (patch: SeriesEditPatch) => {
    if (!editingSeries) return;
    const db = await libraryDb();
    const updated: Series = {
      ...editingSeries,
      name: patch.name,
      author: patch.author,
      notes: patch.notes,
      sourceLanguage: patch.sourceLanguage,
      targetLanguage: patch.targetLanguage,
      updatedAt: new Date(),
    };
    await db.put("series", updated);
    setEditingSeries(null);
    refresh();
  };

  // Cascade-delete: server-side page sessions first (best effort, individual
  // 404s ignored), then local pages, chapters, and finally the series row.
  const handleDeleteSeries = async () => {
    if (!deletingSeries) return;
    const target = deletingSeries;
    const db = await libraryDb();
    try {
      const chapters = await db.getAllFromIndex("chapters", "by-series", target.id);
      for (const ch of chapters) {
        const pages = await db.getAllFromIndex("pages", "by-chapter", ch.id);
        for (const p of pages) {
          try { await api.deletePage(p.serverPageId); }
          catch { /* server-side session may already be gone — ignore */ }
          await db.delete("pages", p.id);
        }
        await db.delete("chapters", ch.id);
      }
      await db.delete("series", target.id);
      toast(`Deleted “${target.name}”`, "info");
    } catch (err) {
      toast(`Failed to delete series: ${(err as Error).message}`, "error");
    } finally {
      setDeletingSeries(null);
      setEditingSeries(null);
      refresh();
    }
  };

  const handleCreateChapter = async (number: number, title?: string, gallery?: GallerySubmitInfo) => {
    if (!pendingChapterSeriesId) return;
    const db = await libraryDb();
    const chapterId = crypto.randomUUID();
    await db.put("chapters", {
      id: chapterId,
      seriesId: pendingChapterSeriesId,
      number,
      title,
      pageIds: [],
      createdAt: new Date(),
      updatedAt: new Date(),
    });
    setPendingChapterSeriesId(null);
    if (gallery) {
      // Kick off the download in the background and jump into the chapter so
      // the user watches tiles fill in. Errors surface as a toast.
      useDownloadStore
        .getState()
        .startDownload(chapterId, gallery.galleryId, gallery.pageCount)
        .catch((err) => toast(`Download failed: ${(err as Error).message}`, "error"));
      navigate(`/chapter/${chapterId}`);
    } else {
      refresh();
    }
  };

  return (
    <div className="bg-desk h-full flex flex-col font-sans text-ink">
      <DeskHeader
        section="Library"
        right={
          <>
            <input
              placeholder="Search ⌕"
              className="bg-transparent border border-ink-3/40 rounded-[2px] px-3 py-[7px] text-[12px] font-serif italic text-ink-2 w-[200px] outline-none focus:border-ink"
            />
            <InkButton onClick={() => setShowNewSeries(true)}>+ new series</InkButton>
          </>
        }
      />

      <main className="px-10 pt-8 pb-15 overflow-auto flex-1">
        <div className="flex items-end justify-between mb-1.5 pb-3.5 border-b border-ink-3/15">
          <div>
            <h1 className="font-serif text-[32px] font-semibold m-0 tracking-[0.005em]">On the desk</h1>
            <p className="font-serif italic text-ink-2 text-[14px] mt-2 max-w-[540px] mb-0">
              {series.length === 0
                ? "Nothing yet. Start your first series to begin a translation."
                : `${series.length} series in progress. Open a chapter to enter its workspace.`}
            </p>
          </div>
          {/* aggregate stats — fold these in once you have a counter store */}
          {series.length > 0 && (
            <div className="flex gap-7 font-serif italic text-[12px] text-ink-3">
              <Stat n={series.length} label="series" />
            </div>
          )}
        </div>

        <div className="flex flex-col gap-9 mt-7">
          {series.map((s) => (
            <SeriesShelf
              key={s.id}
              series={s}
              onAddChapter={setPendingChapterSeriesId}
              onEditSeries={setEditingSeries}
              refreshTick={refreshKey}
            />
          ))}
        </div>
      </main>

      <CreateSeriesDialog
        open={showNewSeries}
        onClose={() => setShowNewSeries(false)}
        onSubmit={handleCreateSeries}
      />
      <CreateChapterDialog
        open={!!pendingChapterSeriesId}
        onClose={() => setPendingChapterSeriesId(null)}
        onSubmit={handleCreateChapter}
      />
      <EditSeriesDialog
        open={!!editingSeries && !deletingSeries}
        series={editingSeries}
        onClose={() => setEditingSeries(null)}
        onSubmit={handleEditSeries}
        onRequestDelete={() => setDeletingSeries(editingSeries)}
      />
      <DeleteSeriesConfirmDialog
        open={!!deletingSeries}
        series={deletingSeries}
        onClose={() => setDeletingSeries(null)}
        onConfirm={handleDeleteSeries}
      />
    </div>
  );
}

function Stat({ n, label }: { n: number; label: string }) {
  return (
    <span>
      <span className="font-semibold text-ink not-italic font-serif">{n}</span> {label}
    </span>
  );
}
