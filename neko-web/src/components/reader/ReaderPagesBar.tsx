import { useState } from "react";
import { cn } from "../../util/cn";
import PageThumb from "../shared/PageThumb";
import type { ReaderPageInfo } from "../../stores/readerStore";

interface Props {
  pages: ReaderPageInfo[];
  current: number; // 0-based
  onJump: (index: number) => void;
}

export default function ReaderPagesBar({ pages, current, onJump }: Props) {
  const [draft, setDraft] = useState("");

  const commitJump = () => {
    const n = Number(draft);
    if (!Number.isNaN(n) && n >= 1) {
      onJump(Math.min(pages.length - 1, Math.max(0, n - 1)));
    }
    setDraft("");
  };

  return (
    <div className="flex items-center gap-3 px-4 py-2 bg-ink/90 border-t border-paper/10">
      <div className="flex gap-1.5 overflow-x-auto flex-1 min-w-0">
        {pages.map((p) => (
          <button
            key={p.pageId}
            type="button"
            aria-label={`Go to page ${p.sortOrder + 1}`}
            onClick={() => onJump(p.sortOrder)}
            className={cn(
              "shrink-0 w-12 rounded-[2px] overflow-hidden border cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-hanko focus-visible:outline-offset-2",
              p.sortOrder === current ? "border-hanko" : "border-paper/20 hover:border-paper/50",
            )}
          >
            <PageThumb pageId={p.pageId} />
          </button>
        ))}
      </div>
      <label className="flex items-center gap-1.5 font-serif text-[12px] text-paper/70 shrink-0">
        page
        <input
          aria-label="jump to page"
          value={draft}
          inputMode="numeric"
          placeholder={String(current + 1)}
          onChange={(e) => setDraft(e.target.value.replace(/[^0-9]/g, ""))}
          onKeyDown={(e) => {
            if (e.key === "Enter") commitJump();
          }}
          className="w-12 bg-paper/10 rounded-sm px-1.5 py-0.5 text-paper text-right tabular-nums outline-none focus:bg-paper/20 focus-visible:outline focus-visible:outline-2 focus-visible:outline-hanko focus-visible:outline-offset-2"
        />
      </label>
    </div>
  );
}
