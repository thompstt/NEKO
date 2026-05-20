/**
 * StageDetailPopover — anchored to a clicked PipelineStamp.
 * Shows provider · last run · confidence + actions to swap or re-run.
 *
 * Positioning is the caller's job (provide an anchor rect). Renders into
 * a portal so it can escape the workspace overflow:hidden.
 */

import { createPortal } from "react-dom";
import type { PipelineStage } from "../../api/types";
import { STAGE_BY_ID } from "../../util/stageDef";
import HankoStamp from "../shared/HankoStamp";
import InkButton from "../shared/InkButton";

interface Props {
  stage: PipelineStage;
  /** Bounding rect of the anchor element. */
  anchorRect: DOMRect;
  provider: string;
  resource: string;
  lastRunSummary?: string;
  confidence?: { average: number; lowest: number; lowestRegion: number };
  stageState: "queued" | "running" | "done";
  onSwap: () => void;
  onRerun: () => void;
  onClose: () => void;
}

export default function StageDetailPopover({ stage, anchorRect, provider, resource, lastRunSummary, confidence, stageState, onSwap, onRerun, onClose }: Props) {
  const s = STAGE_BY_ID[stage];
  // anchor center, popover below
  const top = anchorRect.bottom + 12;
  const left = anchorRect.left + anchorRect.width / 2 - 170;
  return createPortal(
    <>
      <div className="fixed inset-0 z-40" onClick={onClose} />
      <div
        className="fixed z-50 w-[340px] bg-page rounded-[3px] border border-ink-3/20 shadow-popover overflow-hidden"
        style={{ top, left }}
      >
        {/* anchor tip */}
        <div className="absolute -top-1.5 left-[170px] w-3 h-3 bg-page border-t border-l border-ink-3/20" style={{ transform: "translateX(-50%) rotate(45deg)" }} />

        <header className="px-4.5 pt-3.5 pb-2.5 border-b border-ink-3/15 flex items-center gap-2.5">
          <HankoStamp glyph={s.kanji} color={s.hex} size={28} />
          <div>
            <div className="font-serif text-[15px] font-semibold">{s.label.toUpperCase()}</div>
            <div className="font-serif italic text-[11px] text-ink-3">read the Japanese{/* per-stage descriptions; ideally store on STAGE_DEFS */}</div>
          </div>
          <span className="ml-auto font-serif italic text-[11px] flex items-center gap-1" style={{ color: stageState === "done" ? "var(--color-status-ok)" : stageState === "running" ? s.hex : "var(--color-ink-3)" }}>
            <span className="w-1.5 h-1.5 rounded-full" style={{ background: stageState === "done" ? "var(--color-status-ok)" : stageState === "running" ? s.hex : "var(--color-ink-3)" }} />
            {stageState}
          </span>
        </header>
        <div className="px-4.5 py-3">
          <DetailRow label="provider" value={provider} sub={resource} />
          {lastRunSummary && <DetailRow label="last run" value={lastRunSummary} />}
          {confidence && (
            <DetailRow label="confidence" value={`${confidence.average.toFixed(2)} avg`} sub={`lowest: ${confidence.lowest.toFixed(2)} (region ${confidence.lowestRegion})`} />
          )}
        </div>
        <div className="px-4.5 py-2.5 border-t border-ink-3/15 bg-cream flex justify-between gap-2">
          <InkButton variant="ghost" small onClick={onSwap}>swap provider…</InkButton>
          <InkButton variant="primary" small onClick={onRerun}>↻ re-run</InkButton>
        </div>
      </div>
    </>,
    document.body,
  );
}

function DetailRow({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="grid items-start gap-3 py-1.5 border-b border-ink-3/[0.07] last:border-b-0" style={{ gridTemplateColumns: "80px 1fr" }}>
      <span className="label-section pt-0.5">{label}</span>
      <div>
        <div className="font-serif text-[13px] text-ink">{value}</div>
        {sub && <div className="font-serif italic text-[11px] text-ink-3 mt-0.5">{sub}</div>}
      </div>
    </div>
  );
}
