import { useEffect, useState } from "react";
import { cn } from "../../util/cn";
import {
  useReaderStore,
  type FitMode,
  type ScrollMode,
  type ReaderViewMode,
} from "../../stores/readerStore";

const scrollModes: [ScrollMode, string][] = [
  ["continuous", "Continuous"],
  ["paged", "Paged"],
];
const views: [ReaderViewMode, string][] = [
  ["translated", "訳 Translated"],
  ["original", "原 Original"],
];
const fits: [FitMode, string][] = [
  ["fit-height", "Fit height"],
  ["fit-width", "Fit width"],
  ["actual", "Actual"],
];

function Seg({
  active,
  onClick,
  children,
  label,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
  label: string;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        "px-2.5 py-1 font-serif text-[12px] rounded-sm cursor-pointer transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-hanko focus-visible:outline-offset-2",
        active ? "bg-hanko text-paper" : "text-paper/70 hover:text-paper",
      )}
    >
      {children}
    </button>
  );
}

export default function ReaderOptions() {
  const scrollMode = useReaderStore((s) => s.scrollMode);
  const view = useReaderStore((s) => s.view);
  const fitMode = useReaderStore((s) => s.fitMode);
  const zoomPct = useReaderStore((s) => s.zoomPct);
  const setScrollMode = useReaderStore((s) => s.setScrollMode);
  const setView = useReaderStore((s) => s.setView);
  const setFitMode = useReaderStore((s) => s.setFitMode);
  const setZoomPct = useReaderStore((s) => s.setZoomPct);

  const [draft, setDraft] = useState(String(zoomPct));
  useEffect(() => setDraft(String(zoomPct)), [zoomPct]);

  const commitZoom = () => {
    const n = draft.trim() === "" ? NaN : Number(draft);
    if (!Number.isNaN(n)) {
      setFitMode("actual");
      setZoomPct(n);
    } else {
      setDraft(String(zoomPct));
    }
  };

  return (
    <div className="flex flex-wrap items-center justify-center gap-x-5 gap-y-2 px-6 py-2 text-paper">
      <div className="flex gap-1">
        {scrollModes.map(([m, lbl]) => (
          <Seg key={m} label={lbl} active={scrollMode === m} onClick={() => setScrollMode(m)}>
            {lbl}
          </Seg>
        ))}
      </div>
      <div className="flex gap-1">
        {views.map(([v, lbl]) => (
          <Seg key={v} label={lbl} active={view === v} onClick={() => setView(v)}>
            {lbl}
          </Seg>
        ))}
      </div>
      <div className="flex gap-1">
        {fits.map(([f, lbl]) => (
          <Seg key={f} label={lbl} active={fitMode === f} onClick={() => setFitMode(f)}>
            {lbl}
          </Seg>
        ))}
      </div>
      <label className="flex items-center gap-1.5 font-serif text-[12px] text-paper/70">
        zoom
        <input
          aria-label="zoom percentage"
          value={draft}
          inputMode="numeric"
          onChange={(e) => setDraft(e.target.value.replace(/[^0-9]/g, ""))}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              commitZoom();
              (e.target as HTMLInputElement).blur();
            }
          }}
          onBlur={commitZoom}
          className="w-14 bg-paper/10 rounded-sm px-1.5 py-0.5 text-paper text-right tabular-nums outline-none focus:bg-paper/20"
        />
        %
      </label>
    </div>
  );
}
