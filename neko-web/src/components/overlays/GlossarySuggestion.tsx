/**
 * GlossarySuggestion — inline popover at a detected term. Click "apply" to
 * route the gloss into the active translation. Click the term in OCR text
 * to open this.
 */

import HankoStamp from "../shared/HankoStamp";
import InkButton from "../shared/InkButton";

interface Props {
  term: string;        // ja
  gloss: string;       // en
  note?: string;       // free-form metadata "added by you, used 47x"
  onApply: () => void;
  onDismiss: () => void;
}

export default function GlossarySuggestion({ term, gloss, note, onApply, onDismiss }: Props) {
  return (
    <div className="w-[360px] bg-page rounded-[3px] border border-ink-3/20 shadow-popover overflow-hidden">
      <div className="px-4 py-3 border-b border-ink-3/15 flex items-center gap-2 bg-hanko-soft">
        <HankoStamp glyph="用" size={22} tilt={-4} />
        <span className="font-serif text-[13px] font-semibold">Glossary match</span>
        <span className="ml-auto font-serif italic text-[11px] text-ink-3">1 entry</span>
      </div>
      <div className="px-4 py-3">
        <div className="flex items-baseline gap-3 mb-1.5">
          <span className="font-serif-ja text-[20px] text-ink">{term}</span>
          <span className="font-serif italic text-ink-3 text-[14px]">→</span>
          <span className="font-serif text-[17px] text-ink font-medium">{gloss}</span>
        </div>
        {note && <div className="font-serif italic text-[12px] text-ink-3">{note}</div>}
      </div>
      <div className="px-4 py-2.5 border-t border-ink-3/15 bg-cream flex gap-2">
        <InkButton variant="ghost" small onClick={onDismiss}>dismiss</InkButton>
        <span className="flex-1" />
        <InkButton variant="primary" small onClick={onApply}>apply to translation</InkButton>
      </div>
    </div>
  );
}
