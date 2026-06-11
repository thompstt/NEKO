/**
 * SeriesShelf — one wide row in the library: series header (title / author /
 * year / chapter count / "edit series") plus a horizontal strip of
 * ChapterCovers with a trailing "+ new chapter" tile.
 */

import { useEffect, useState } from "react";
import type { Series, Chapter } from "../../db/libraryDb";
import { libraryDb } from "../../db/libraryDb";
import { api } from "../../api/client";
import type { PipelineStage } from "../../api/types";
import ChapterCover from "./ChapterCover";

interface Props {
  series: Series;
  onAddChapter: (seriesId: string) => void;
  onEditSeries: (series: Series) => void;
  /** Bump this to force a re-fetch of chapters/aggregates (e.g. after creating a chapter). */
  refreshTick?: number;
}

export default function SeriesShelf({ series, onAddChapter, onEditSeries, refreshTick = 0 }: Props) {
  const [chapters, setChapters] = useState<Chapter[]>([]);
  /** chapterId -> { pageCount, completedStages, firstPageId } */
  const [aggregates, setAggregates] = useState<Record<string, { pageCount: number; completedStages: PipelineStage[]; firstPageId?: string }>>({});

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const db = await libraryDb();
      const list = await db.getAllFromIndex("chapters", "by-series", series.id);
      list.sort((a, b) => a.number - b.number);
      if (!cancelled) setChapters(list);

      // Aggregate completed-stage union per chapter (all requests in parallel).
      const chapterPages = await Promise.all(
        list.map(async (c) => {
          const pages = await db.getAllFromIndex("pages", "by-chapter", c.id);
          pages.sort((a, b) => a.sortOrder - b.sortOrder);
          return { chapter: c, pages };
        }),
      );
      const allDetails = await Promise.all(
        chapterPages.flatMap(({ pages }) =>
          pages.map((p) => api.getPage(p.serverPageId).catch(() => null)),
        ),
      );
      let idx = 0;
      const out: typeof aggregates = {};
      for (const { chapter, pages } of chapterPages) {
        const stagesUnion = new Set<PipelineStage>();
        for (let i = 0; i < pages.length; i++) {
          const detail = allDetails[idx++];
          if (detail) detail.completedStages.forEach((s) => stagesUnion.add(s as PipelineStage));
        }
        out[chapter.id] = {
          pageCount: pages.length,
          completedStages: [...stagesUnion],
          firstPageId: pages[0]?.serverPageId,
        };
      }
      if (!cancelled) setAggregates(out);
    })();
    return () => { cancelled = true; };
  }, [series.id, refreshTick]);

  return (
    <section>
      {/* series header */}
      <header className="flex items-baseline justify-between mb-4 pb-2.5 border-b border-ink-3/15">
        <div className="flex items-baseline gap-3.5 min-w-0">
          <h2 className="font-serif text-[22px] font-semibold m-0">{series.name}</h2>
          {series.author && (
            <span className="font-serif italic text-[13px] text-ink-2">by {series.author}</span>
          )}
        </div>
        <div className="flex items-center gap-3.5 shrink-0">
          <span className="font-sans text-[10px] tracking-[0.14em] uppercase text-ink-3">
            {chapters.length} chapter{chapters.length === 1 ? "" : "s"}
          </span>
          <button
            onClick={() => onEditSeries(series)}
            className="bg-transparent border-0 text-ink-3 font-serif italic text-[12px] cursor-pointer hover:text-ink"
          >
            edit series
          </button>
        </div>
      </header>

      <div className="flex items-start gap-5 flex-wrap">
        {chapters.map((c) => {
          const agg = aggregates[c.id] ?? { pageCount: 0, completedStages: [] as PipelineStage[] };
          return (
            <ChapterCover
              key={c.id}
              seriesName={series.name}
              chapter={c}
              completedStages={agg.completedStages}
              pageCount={agg.pageCount}
              firstPageId={agg.firstPageId}
            />
          );
        })}

        {/* "+ new chapter" tile */}
        <button
          onClick={() => onAddChapter(series.id)}
          className="w-[168px] h-[252px] border-[1.5px] border-dashed border-ink-3/40 rounded-[2px] flex flex-col items-center justify-center gap-2 cursor-pointer bg-transparent hover:bg-cream transition-colors"
        >
          <span className="font-serif italic text-[32px] leading-none text-ink-2">+</span>
          <span className="font-serif italic text-[12px] text-ink-3">new chapter</span>
        </button>
      </div>
    </section>
  );
}
