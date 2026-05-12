import { useState, useEffect } from "react";
import type { TextRegion, RegionType } from "../../api/types";

interface Props {
  regions: TextRegion[];
  onFilter: (filtered: TextRegion[]) => void;
}

export default function DetectionTuningPanel({ regions, onFilter }: Props) {
  const [showBubble, setShowBubble] = useState(true);
  const [showCaption, setShowCaption] = useState(true);
  const [showSfx, setShowSfx] = useState(true);
  const [minConfidence, setMinConfidence] = useState(0);

  const applyFilter = (bubble: boolean, caption: boolean, sfx: boolean, conf: number) => {
    const typeFilter: Set<RegionType> = new Set();
    if (bubble) typeFilter.add("bubble");
    if (caption) typeFilter.add("caption");
    if (sfx) typeFilter.add("sfx");
    onFilter(regions.filter((r) => typeFilter.has(r.regionType) && r.confidence >= conf));
  };

  useEffect(() => {
    applyFilter(showBubble, showCaption, showSfx, minConfidence);
  }, [regions]);

  const toggle = (type: RegionType) => {
    const newBubble = type === "bubble" ? !showBubble : showBubble;
    const newCaption = type === "caption" ? !showCaption : showCaption;
    const newSfx = type === "sfx" ? !showSfx : showSfx;
    if (type === "bubble") setShowBubble(newBubble);
    if (type === "caption") setShowCaption(newCaption);
    if (type === "sfx") setShowSfx(newSfx);
    applyFilter(newBubble, newCaption, newSfx, minConfidence);
  };

  return (
    <div className="space-y-4">
      <h3 className="text-xs font-semibold uppercase text-neutral-400">Region Filters</h3>
      <div className="space-y-2">
        {([
          { type: "bubble" as const, label: "Bubbles", color: "bg-blue-500", on: showBubble },
          { type: "caption" as const, label: "Captions", color: "bg-orange-500", on: showCaption },
          { type: "sfx" as const, label: "SFX", color: "bg-green-500", on: showSfx },
        ]).map(({ type, label, color, on }) => (
          <label key={type} className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={on} onChange={() => toggle(type)} className="accent-blue-500" />
            <span className={`h-2 w-2 rounded-full ${color}`} />
            {label}
            <span className="ml-auto text-xs text-neutral-500">
              {regions.filter((r) => r.regionType === type).length}
            </span>
          </label>
        ))}
      </div>
      <div>
        <label className="mb-1 block text-xs text-neutral-400">
          Min Confidence: {(minConfidence * 100).toFixed(0)}%
        </label>
        <input type="range" min={0} max={1} step={0.05} value={minConfidence}
          onChange={(e) => {
            const val = parseFloat(e.target.value);
            setMinConfidence(val);
            applyFilter(showBubble, showCaption, showSfx, val);
          }}
          className="w-full accent-blue-500" />
      </div>
      <div className="text-xs text-neutral-500">{regions.length} total regions</div>
    </div>
  );
}
