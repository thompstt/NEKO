/**
 * DetectionTuningPanel — replaces the right rail when no region is selected
 * and the user wants to adjust detection thresholds. Sliders for confidence,
 * min-region-size, mask dilation, plus type filters. "↻ rerun detect" CTA.
 *
 * Drives config via `api.patchConfig({ detectionThreshold, ... })`. The
 * existing dark-theme implementation also lives in this file; the diff is
 * mostly cosmetic (Tailwind classes + InkButton).
 */

import { useState } from "react";
import SectionLabel from "../shared/SectionLabel";
import InkButton from "../shared/InkButton";
import type { RegionType } from "../../api/types";
import { cn } from "../../util/cn";

interface Props {
  initialThreshold: number;
  initialMinSize: number;
  initialMaskDilation: number;
  initialTypes: RegionType[];
  /** Number of regions in each detected type after the current settings are applied. */
  regionCounts: Record<RegionType, number>;
  onApply: (next: { threshold: number; minSize: number; maskDilation: number; types: RegionType[] }) => void;
}

export default function DetectionTuningPanel(props: Props) {
  const [threshold, setThreshold] = useState(props.initialThreshold);
  const [minSize, setMinSize] = useState(props.initialMinSize);
  const [dilation, setDilation] = useState(props.initialMaskDilation);
  const [types, setTypes] = useState<RegionType[]>(props.initialTypes);

  const toggleType = (t: RegionType) => setTypes((cur) => cur.includes(t) ? cur.filter(x => x !== t) : [...cur, t]);

  return (
    <div className="flex flex-col flex-1 min-h-0">
      <div className="px-[22px] pt-4 pb-3 border-b border-ink-3/15 shrink-0">
        <div className="font-serif text-[17px] font-semibold">Detection tuning</div>
        <div className="font-serif italic text-ink-3 text-[12px] mt-1">
          Adjust then re-run detection on this page.
        </div>
      </div>

      <div className="overflow-y-auto flex-1 px-[22px] py-4">
        <Slider label="Confidence threshold" value={threshold} max={1} onChange={setThreshold} format={(v) => v.toFixed(2)} hint="regions below are dropped" />
        <Slider label="Min region size" value={minSize} max={200} unit="px" onChange={setMinSize} hint="filters speckle noise" />
        <Slider label="Mask dilation" value={dilation} max={20} unit="px" onChange={setDilation} hint="how far to expand bubble fills" />

        <SectionLabel className="block mt-2 mb-2.5">detect for region types</SectionLabel>
        <CheckRow label="bubble"  count={props.regionCounts.bubble  ?? 0} on={types.includes("bubble")}  onToggle={() => toggleType("bubble")} />
        <CheckRow label="caption" count={props.regionCounts.caption ?? 0} on={types.includes("caption")} onToggle={() => toggleType("caption")} />
        <CheckRow label="sfx"     count={props.regionCounts.sfx     ?? 0} on={types.includes("sfx")}     onToggle={() => toggleType("sfx")} />
      </div>

      <div className="px-[22px] py-3 border-t border-ink-3/15 flex gap-2 justify-between shrink-0">
        <InkButton variant="ghost" small>revert</InkButton>
        <InkButton variant="primary" small onClick={() => props.onApply({ threshold, minSize, maskDilation: dilation, types })}>↻ rerun detect</InkButton>
      </div>
    </div>
  );
}

function Slider({ label, value, max, unit, onChange, format, hint }: {
  label: string; value: number; max: number; unit?: string;
  onChange: (v: number) => void; format?: (v: number) => string; hint?: string;
}) {
  const pct = (value / max) * 100;
  return (
    <div className="mb-[18px]">
      <div className="flex justify-between mb-1.5">
        <span className="font-serif text-[13px]">{label}</span>
        <span className="font-mono text-[12px] text-hanko">
          {format ? format(value) : value}{unit && ` ${unit}`}
        </span>
      </div>
      <input
        type="range"
        min={0}
        max={max}
        step={max <= 1 ? 0.05 : 1}
        value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
        className="w-full accent-hanko"
        style={{ height: 6, background: `linear-gradient(to right, var(--color-ink) ${pct}%, var(--color-rule-soft) ${pct}%)`, borderRadius: 999 }}
      />
      {hint && <div className="font-serif italic text-[10px] text-ink-3 mt-1">{hint}</div>}
    </div>
  );
}

function CheckRow({ label, count, on, onToggle }: { label: string; count: number; on: boolean; onToggle: () => void }) {
  return (
    <label className="flex items-center py-1.5 border-b border-ink-3/15 cursor-pointer">
      <span
        className={cn(
          "w-[18px] h-[18px] rounded-[2px] flex items-center justify-center font-serif-ja font-bold text-[11px] mr-2.5",
          on ? "bg-ink text-page border-[1.5px] border-ink" : "bg-transparent border-[1.5px] border-ink-3/40 text-ink-3",
        )}
      >{on ? "✓" : ""}</span>
      <input type="checkbox" checked={on} onChange={onToggle} className="sr-only" />
      <span className="flex-1 font-serif text-[13px]" style={{ color: on ? "var(--color-ink)" : "var(--color-ink-3)" }}>{label}</span>
      <span className="font-serif italic text-[11px] text-ink-3">{count} found</span>
    </label>
  );
}
