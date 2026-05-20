/**
 * ProgressDots — the at-a-glance 5-dot indicator. One dot per pipeline stage,
 * filled in its stage color when complete, otherwise a faint placeholder.
 *
 * Used in the library, page strip, page tiles, anywhere we need to convey
 * "how far along is this page" in 60 pixels or less.
 */

import { STAGE_DEFS } from "../../util/stageDef";
import type { PipelineStage } from "../../api/types";

interface Props {
  done: PipelineStage[];
  size?: number;
  gap?: number;
}

export default function ProgressDots({ done, size = 5, gap = 3 }: Props) {
  return (
    <span className="inline-flex items-center" style={{ gap }}>
      {STAGE_DEFS.map((s) => (
        <span
          key={s.id}
          className="rounded-full transition-colors"
          style={{
            width: size,
            height: size,
            background: done.includes(s.id) ? s.hex : "rgba(184, 168, 144, 0.33)",
          }}
          title={`${s.label}${done.includes(s.id) ? " ✓" : ""}`}
        />
      ))}
    </span>
  );
}
