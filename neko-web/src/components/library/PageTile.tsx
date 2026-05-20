/**
 * PageTile — one tile inside a chapter's page grid. Shows the page preview
 * (rendered → inpainted → original fallback), progress dots, and any review
 * sticky notes.
 *
 * Click → navigate to the workspace for that page.
 */

import { Link } from "react-router";
import type { PipelineStage } from "../../api/types";
import ProgressDots from "../shared/ProgressDots";
import HankoStamp from "../shared/HankoStamp";
import PageThumb from "../shared/PageThumb";
import { STAGE_DEFS } from "../../util/stageDef";

interface Props {
  pageId: string;
  pageNumber: number;          // page number in the chapter (1-indexed)
  completedStages: PipelineStage[];
  current?: boolean;            // open in the workspace right now
  flagged?: boolean;            // "review me" sticky
  inReview?: boolean;           // someone has it open in review mode
}

export default function PageTile({ pageId, pageNumber, completedStages, current, flagged, inReview }: Props) {
  const isDone = completedStages.length === STAGE_DEFS.length;

  return (
    <Link to={`/workspace/${pageId}`} className="flex flex-col gap-2 cursor-pointer relative text-ink no-underline">
      <div
        className="relative"
        style={{
          padding: current ? 3 : 0,
          background: current ? "var(--color-hanko)" : "transparent",
          borderRadius: current ? 3 : 0,
        }}
      >
        {/* the page itself */}
        <div className="aspect-[2/3] bg-page shadow-cover relative overflow-hidden rounded-[2px]">
          <PageThumb pageId={pageId} completedStages={completedStages} alt={`page ${pageNumber}`} />

          {/* hanko "完" stamp on done pages */}
          {isDone && (
            <div className="absolute bottom-2 right-2">
              <HankoStamp glyph="完" size={30} tilt={-5} />
            </div>
          )}
          {flagged && (
            <span
              className="absolute top-2 right-2 px-2 py-[3px] text-[10px] italic font-serif shadow-stamp"
              style={{ background: "var(--color-stickynote)", color: "var(--color-stickynote-ink)", transform: "rotate(6deg)" }}
            >
              review me
            </span>
          )}
          {inReview && (
            <span className="absolute bottom-2 left-2 bg-ink text-page font-serif italic text-[9px] px-1.5 py-[3px]">
              in review
            </span>
          )}
        </div>

        {current && (
          <span
            className="absolute -top-2 -right-2 bg-hanko text-page font-serif italic px-2 py-[3px] text-[9px] shadow-stamp"
            style={{ transform: "rotate(8deg)" }}
          >
            open
          </span>
        )}
      </div>

      <div className="flex items-center justify-between px-0.5">
        <span className={`font-serif italic text-[12px] ${current ? "text-hanko font-semibold" : "text-ink-2"}`}>
          p. {String(pageNumber).padStart(3, "0")}
        </span>
        <ProgressDots done={completedStages} size={5} />
      </div>
    </Link>
  );
}
