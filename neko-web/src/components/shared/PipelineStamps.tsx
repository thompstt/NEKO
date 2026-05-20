/**
 * PipelineStamps — the row of vermillion hanko-style stamps that lives in the
 * workspace header. Five stages, each with a kanji glyph. Tilts vary per stage
 * to feel like physically-applied stamps. State driven by `done` / `active`.
 *
 * Reads only — does NOT trigger pipeline runs. To trigger a stage, click and
 * open the StageDetailPopover (separate component). Used to be `PipelineToolbar`.
 *
 * size="sm" yields the compact variant used inside the ChapterView header.
 */

import { STAGE_DEFS } from "../../util/stageDef";
import type { PipelineStage } from "../../api/types";

interface Props {
  done?: PipelineStage[];
  active?: PipelineStage | null;
  size?: "sm" | "md";
  onStageClick?: (stage: PipelineStage) => void;
}

export default function PipelineStamps({ done = [], active = null, size = "md", onStageClick }: Props) {
  const sq = size === "sm" ? 22 : 30;
  const fontSize = size === "sm" ? 12 : 16;
  const gap = size === "sm" ? "gap-2.5" : "gap-3.5";
  const labelSize = size === "sm" ? "text-[8px]" : "text-[9px]";

  return (
    <div className={`flex items-center ${gap}`}>
      {STAGE_DEFS.map((s, i) => {
        const isDone = done.includes(s.id);
        const isActive = s.id === active;
        const filled = isDone || isActive;
        const tilt = isActive ? -3 : i % 2 ? 1 : -1;

        return (
          <button
            key={s.id}
            type="button"
            onClick={() => onStageClick?.(s.id)}
            className="group flex flex-col items-center gap-1 cursor-pointer outline-none"
            aria-label={`${s.label} stage`}
          >
            <div
              className={`flex items-center justify-center font-serif-ja font-bold transition-shadow ${
                filled ? "shadow-stamp text-page" : "text-ink-3"
              }`}
              style={{
                width: sq,
                height: sq,
                borderRadius: 4,
                background: filled ? s.hex : "transparent",
                border: filled ? `1.5px solid ${s.hex}` : "1.5px solid #8a7a6666",
                opacity: isDone && !isActive ? 0.55 : 1,
                transform: `rotate(${tilt}deg)`,
                fontSize,
              }}
            >
              {s.kanji}
            </div>
            <div
              className={`${labelSize} font-sans uppercase tracking-[0.06em] ${
                isActive ? "font-semibold" : ""
              }`}
              style={{ color: isActive ? s.hex : "var(--color-ink-3)" }}
            >
              {s.label}
            </div>
          </button>
        );
      })}
    </div>
  );
}
