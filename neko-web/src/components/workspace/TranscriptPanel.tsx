/**
 * TranscriptPanel — the default right-rail panel for the workspace.
 * Renders each detected region as an editorial transcript row showing
 * original Japanese and the translated English plus the font selection.
 *
 * Click a row → select that region on the canvas (drives `selectedRegionIndex`
 * in the workspace store).
 */

import type { TextRegion, OcrResponse, TranslationResponse, RegionType } from "../../api/types";
import SectionLabel from "../shared/SectionLabel";
import InkButton from "../shared/InkButton";
import { cn } from "../../util/cn";

interface Props {
  regions: TextRegion[];
  ocr?: OcrResponse;
  translation?: TranslationResponse;
  selectedIndex: number | null;
  onSelect: (idx: number) => void;
  onMarkDone: () => void;
}

export default function TranscriptPanel({ regions, ocr, translation, selectedIndex, onSelect, onMarkDone }: Props) {
  const reviewedCount = translation?.translations.length ?? 0;
  return (
    <aside className="border-l border-ink-3/20 flex flex-col overflow-hidden">
      <div className="px-[22px] pt-4 pb-3 border-b border-ink-3/15 flex items-baseline justify-between shrink-0">
        <div className="font-serif text-[17px] font-semibold">Transcript</div>
        <SectionLabel>
          {regions.length} regions · ja → en
        </SectionLabel>
      </div>
      <div className="overflow-y-auto flex-1">
        {regions.map((r, i) => (
          <TranscriptRow
            key={i}
            n={i + 1}
            type={r.regionType}
            ja={ocr?.texts[i]?.text ?? ""}
            en={translation?.translations[i]?.translatedText ?? ""}
            font={r.fontHints?.fontFamily ?? "Comic Neue"}
            selected={i === selectedIndex}
            onClick={() => onSelect(i)}
          />
        ))}
      </div>
      <div className="px-[22px] py-3 border-t border-ink-3/15 flex justify-between items-center shrink-0">
        <span className="font-serif italic text-[11px] text-ink-3">
          {reviewedCount} of {regions.length} reviewed
        </span>
        <InkButton variant="primary" small onClick={onMarkDone}>
          Mark page done
        </InkButton>
      </div>
    </aside>
  );
}

interface RowProps {
  n: number;
  type: RegionType;
  ja: string;
  en: string;
  font: string;
  selected?: boolean;
  onClick: () => void;
}

function TranscriptRow({ n, type, ja, en, font, selected, onClick }: RowProps) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "block w-full text-left px-[22px] py-3.5 border-b border-ink-3/15 cursor-pointer",
        selected ? "border-l-2 border-l-hanko bg-gradient-to-r from-hanko-soft to-transparent" : "border-l-2 border-l-transparent hover:bg-cream",
      )}
    >
      <div className="flex items-baseline justify-between mb-2">
        <div className="flex items-baseline gap-2">
          <span className="font-serif italic text-ink-2 text-[11px]">{n}.</span>
          <span
            className={cn(
              "font-sans text-[9px] tracking-[0.14em] uppercase",
              type === "sfx" ? "text-hanko" : "text-ink-3",
            )}
          >
            {type}
          </span>
        </div>
        <span className="font-serif italic text-[10px] text-ink-3">{font}</span>
      </div>
      {ja && <div className="font-serif-ja text-[14px] text-ink-2 mb-1">{ja}</div>}
      {en && <div className="font-serif text-[15px] text-ink leading-[1.35]">{en}</div>}
    </button>
  );
}
