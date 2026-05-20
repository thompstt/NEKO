/**
 * StickyInspector — the tilted yellow Post-It that floats over the canvas
 * bottom-right showing a quick summary of the selected region. Click "pin"
 * to expand into the full right-rail RegionInspector.
 *
 * Goes away if no region is selected.
 */

import type { TextRegion, RecognizedText, TranslatedText } from "../../api/types";
import type { ScreenRect } from "./projection";
import { cn } from "../../util/cn";

interface Props {
  region: TextRegion;
  regionIndex: number;
  ocr?: RecognizedText;
  translation?: TranslatedText;
  anchorRect: ScreenRect | null;
  onPin: () => void;
  onDelete: () => void;
}

export default function StickyInspector({ region, regionIndex, ocr, translation, anchorRect, onPin, onDelete }: Props) {
  const anchorStyle: React.CSSProperties = anchorRect
    ? {
        left: clamp(anchorRect.left + anchorRect.width + 12, 12, 99999),
        top:  clamp(anchorRect.top, 12, 99999),
      }
    : { right: 24, bottom: 28 };
  return (
    <div
      className="absolute w-[232px] px-4 py-3.5 shadow-sticky font-sans text-[11px]"
      style={{
        ...anchorStyle,
        background: "var(--color-stickynote)",
        color: "var(--color-stickynote-ink)",
        transform: "rotate(-1.5deg)",
      }}
    >
      <div className="flex items-baseline justify-between mb-1">
        <span className="font-serif text-[13px] font-semibold">
          Region {regionIndex + 1} — {region.regionType}
        </span>
        <button
          onClick={onPin}
          className="font-serif italic text-[11px] cursor-pointer bg-transparent border-0"
          style={{ color: "#7a5a26" }}
        >
          ↗ pin
        </button>
      </div>
      <div className="text-[10px] italic mb-2.5" style={{ color: "#7a5a26" }}>
        confidence {(region.confidence * 100).toFixed(0)}%
        {ocr && ` · paddleocr-vl`}
      </div>

      {translation && (
        <div
          className="mt-2.5 pt-2.5 font-serif italic text-[11px]"
          style={{ borderTop: "1px dashed #7a5a2655", color: "#3d3014" }}
        >
          "{translation.translatedText}"
        </div>
      )}

      <div className="mt-2.5 pt-2.5 flex gap-1.5" style={{ borderTop: "1px dashed #7a5a2655" }}>
        <TinyBtn onClick={onPin} filled>edit</TinyBtn>
        <TinyBtn onClick={onDelete} danger>delete</TinyBtn>
      </div>
    </div>
  );
}

function clamp(v: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, v));
}

function TinyBtn({
  filled,
  danger,
  ...rest
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { filled?: boolean; danger?: boolean }) {
  const color = danger ? "#9b2520" : "#3d3014";
  return (
    <button
      {...rest}
      className={cn(
        "font-serif italic text-[10px] px-2 py-[3px] rounded-[2px] cursor-pointer transition-colors",
      )}
      style={{
        background: filled ? color : "transparent",
        color: filled ? "var(--color-stickynote)" : color,
        border: filled ? `1px solid ${color}` : `1px solid ${color}66`,
      }}
    />
  );
}
