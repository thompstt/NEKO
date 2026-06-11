/**
 * SeriesShelf — one wide row in the library: series header (title / author /
 * chapter count / "edit series") plus a strip of ChapterCovers with a
 * trailing "+ new chapter" tile. Chapter metadata comes from the server
 * library tree (passed down); per-page stage aggregates still fan out to
 * GET /pages/{id}.
 */

import { useEffect, useState } from "react";
import type { ChapterRecord, SeriesRecord, PipelineStage } from "../../api/types";
import { api } from "../../api/client";
import ChapterCover from "./ChapterCover";

interface Props {
  series: SeriesRecord;
  chapters: ChapterRecord[];
  onAddChapter: (seriesId: string) => void;
  onEditSeries: (series: SeriesRecord) => void;
}

export default function SeriesShelf({ series, chapters, onAddChapter, onEditSeries }: Props) {
  /** chapterId -> completed-stage union across the chapter's pages. */
  const [aggregates, setAggregates] = useState<Record<string, PipelineStage[]>>({});

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const out: Record<string, PipelineStage[]> = {};
      await Promise.all(
        chapters.map(async (c) => {
          const details = await Promise.all(
            c.pages.map((p) => api.getPage(p.pageId).catch(() => null)),
          );
          const union = new Set<PipelineStage>();
          for (const d of details) {
            if (d) d.completedStages.forEach((s) => union.add(s as PipelineStage));
          }
          out[c.id] = [...union];
        }),
      );
      if (!cancelled) setAggregates(out);
    })();
    return () => { cancelled = true; };
  }, [chapters]);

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
        {chapters.map((c) => (
          <ChapterCover
            key={c.id}
            seriesName={series.name}
            chapter={c}
            completedStages={aggregates[c.id] ?? []}
            pageCount={c.pages.length}
            firstPageId={c.pages[0]?.pageId}
          />
        ))}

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
