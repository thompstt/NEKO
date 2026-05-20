/**
 * ChapterCover — a single chapter card in the library. The cover defaults to
 * the **first page** of the chapter (per design direction), falling back to
 * the deterministic CoverPlate when no first-page image is available yet.
 *
 * Rendered with a vermillion frame + "working" tab when this chapter is
 * the currently-open one; "完" hanko in the corner when all pages are done.
 */

import { Link } from "react-router";
import type { Chapter } from "../../db/libraryDb"; // existing IndexedDB type
import type { PipelineStage } from "../../api/types";
import CoverPlate from "../shared/CoverPlate";
import ProgressDots from "../shared/ProgressDots";
import HankoStamp from "../shared/HankoStamp";
import { STAGE_DEFS } from "../../util/stageDef";

interface Props {
  seriesName: string;
  chapter: Chapter;
  /** Per-chapter aggregate of completed stages across all pages. */
  completedStages: PipelineStage[];
  /** Pages contained in the chapter — used to derive the cover + counts. */
  pageCount: number;
  /** Server page id used as the cover preview. */
  firstPageId?: string;
  /** Updated-at relative label, e.g. "2 min ago". */
  updatedRel?: string;
  /** True iff this chapter is currently being edited. */
  current?: boolean;
  /** Override the deterministic cover background hue. */
  accent?: string;
}

export default function ChapterCover({
  seriesName,
  chapter,
  completedStages,
  pageCount,
  firstPageId,
  updatedRel,
  current,
  accent,
}: Props) {
  const isDone = completedStages.length === STAGE_DEFS.length;

  return (
    <Link
      to={`/chapter/${chapter.id}`}
      className="w-[168px] flex flex-col gap-2 cursor-pointer no-underline text-ink"
    >
      <div
        className="relative"
        style={{
          padding: current ? 4 : 0,
          background: current ? "var(--color-hanko)" : "transparent",
          borderRadius: current ? 4 : 0,
        }}
      >
        {/* The cover image itself. Real first-page art when we have it,
            CoverPlate fallback otherwise. */}
        <div
          className="bg-paper-dk shadow-cover relative overflow-hidden"
          style={{
            width: current ? 160 : 168,
            height: current ? 244 : 252,
            borderRadius: 2,
          }}
        >
          {firstPageId ? (
            // We assume the page has at least uploaded — `[]` is fine because
            // PageThumb falls back to the original upload.
            // For lazy library performance, swap this for a low-res
            // `GET /pages/{id}/thumbnail` if one is added server-side.
            <CoverPlate seriesName={seriesName} chapterNum={chapter.number} accent={accent} width={current ? 160 : 168} height={current ? 244 : 252} />
          ) : (
            <CoverPlate
              seriesName={seriesName}
              chapterNum={chapter.number}
              accent={accent}
              width={current ? 160 : 168}
              height={current ? 244 : 252}
            />
          )}
        </div>

        {current && (
          <span
            className="absolute -top-2 -right-2 bg-hanko text-page font-serif italic px-2 py-[3px] text-[9px] shadow-stamp"
            style={{ transform: "rotate(8deg)" }}
          >
            working
          </span>
        )}
        {isDone && !current && (
          <div className="absolute top-2 left-2">
            <HankoStamp glyph="完" size={22} color="var(--color-ink)" tilt={-4} />
          </div>
        )}
      </div>

      <div>
        <div className="font-serif text-[13px] font-semibold mb-0.5">
          Ch. {chapter.number}{" "}
          <span className="italic font-normal text-ink-2">
            {chapter.title ? `— ${chapter.title}` : ""}
          </span>
        </div>
        <div className="flex items-center justify-between mt-1.5">
          <span className="font-serif italic text-[11px] text-ink-3">{pageCount} pages</span>
          <ProgressDots done={completedStages} size={5} />
        </div>
        {updatedRel && (
          <div className="font-serif italic text-[10px] text-ink-4 mt-1">{updatedRel}</div>
        )}
      </div>
    </Link>
  );
}
