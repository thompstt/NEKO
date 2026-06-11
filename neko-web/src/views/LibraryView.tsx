/**
 * LibraryView — the top-level "On the desk" screen.
 *
 * Replaces `src/views/LibraryView.tsx` from the dark theme. Renders:
 *   - DeskHeader with a search box and "+ new series" CTA
 *   - intro title + aggregate stats row
 *   - a stack of SeriesShelf components (one per series)
 *   - CreateSeriesDialog (existing component) when the CTA is clicked
 *
 * Series/chapter metadata comes from the server library (react-query).
 */

import { useState, useMemo } from "react";
import { libraryApi } from "../api/libraryClient";
import { invalidateLibrary } from "../queryClient";
import { useLibrary, seriesSorted, chaptersBySeries, EMPTY_TREE } from "../hooks/useLibrary";
import type { SeriesRecord as Series, ChapterRecord } from "../api/types";

const NO_CHAPTERS: ChapterRecord[] = [];
import DeskHeader from "../components/shared/DeskHeader";
import InkButton from "../components/shared/InkButton";
import SeriesShelf from "../components/library/SeriesShelf";
import {
  CreateSeriesDialog,
  CreateChapterDialog,
  EditSeriesDialog,
  DeleteSeriesConfirmDialog,
  type SeriesEditPatch,
  type GallerySubmitInfo,
} from "../components/library/LibraryDialogs";
import { useToastStore } from "../stores/toastStore";
import { useNavigate } from "react-router";
import { useDownloadStore } from "../stores/downloadStore";

export default function LibraryView() {
  const { data: tree = EMPTY_TREE } = useLibrary();
  const series = seriesSorted(tree);
  const bySeries = useMemo(() => chaptersBySeries(tree), [tree]);
  const [showNewSeries, setShowNewSeries] = useState(false);
  const [pendingChapterSeriesId, setPendingChapterSeriesId] = useState<string | null>(null);
  const [editingSeries, setEditingSeries] = useState<Series | null>(null);
  const [deletingSeries, setDeletingSeries] = useState<Series | null>(null);
  const toast = useToastStore((s) => s.show);
  const navigate = useNavigate();

  const handleCreateSeries = async (name: string, author?: string) => {
    try {
      await libraryApi.createSeries({ name, author });
      invalidateLibrary();
    } catch (err) {
      toast(`Failed to create series: ${(err as Error).message}`, "error");
    }
  };

  const handleEditSeries = async (patch: SeriesEditPatch) => {
    if (!editingSeries) return;
    try {
      await libraryApi.updateSeries(editingSeries.id, patch);
      invalidateLibrary();
    } catch (err) {
      toast(`Failed to save series: ${(err as Error).message}`, "error");
    } finally {
      setEditingSeries(null);
    }
  };

  // Server cascades: chapters, page memberships, and page sessions.
  const handleDeleteSeries = async () => {
    if (!deletingSeries) return;
    const target = deletingSeries;
    try {
      await libraryApi.deleteSeries(target.id);
      toast(`Deleted "${target.name}"`, "info");
    } catch (err) {
      toast(`Failed to delete series: ${(err as Error).message}`, "error");
    } finally {
      setDeletingSeries(null);
      setEditingSeries(null);
      invalidateLibrary();
    }
  };

  const handleCreateChapter = async (number: number, title?: string, gallery?: GallerySubmitInfo) => {
    if (!pendingChapterSeriesId) return;
    try {
      const chapter = await libraryApi.createChapter({
        seriesId: pendingChapterSeriesId,
        number,
        title,
      });
      setPendingChapterSeriesId(null);
      invalidateLibrary();
      if (gallery) {
        useDownloadStore
          .getState()
          .startDownload(chapter.id, gallery.galleryId, gallery.pageCount)
          .catch((err) => toast(`Download failed: ${(err as Error).message}`, "error"));
        navigate(`/chapter/${chapter.id}`);
      }
    } catch (err) {
      toast(`Failed to create chapter: ${(err as Error).message}`, "error");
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
              chapters={bySeries[s.id] ?? NO_CHAPTERS}
              onAddChapter={setPendingChapterSeriesId}
              onEditSeries={setEditingSeries}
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
