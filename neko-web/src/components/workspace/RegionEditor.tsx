import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useToastStore } from "../../stores/toastStore";
import { usePipelineStore } from "../../stores/pipelineStore";
import TextStylePanel from "./TextStylePanel";
import type { TextRegion, OcrResponse, RegionType, RoutingStage, RegionRouting } from "../../api/types";

const ROUTING_STAGES: RoutingStage[] = ["ocr", "translate", "inpaint"];

interface Props {
  pageId: string;
  regionIndex: number;
  regions: TextRegion[];
  onRegionsChange: (regions: TextRegion[]) => void;
  onClose: () => void;
}

export default function RegionEditor({ pageId, regionIndex, regions, onRegionsChange, onClose }: Props) {
  const region = regions[regionIndex];
  const completed = usePipelineStore((s) => s.completedStages);
  const ocrVersion = usePipelineStore((s) => s.stageVersions.ocr);
  const toast = useToastStore((s) => s.show);

  const { data: config } = useQuery({ queryKey: ["config"], queryFn: api.getConfig });
  const stageDefaults: Record<RoutingStage, string[]> = {
    ocr: config?.ocrRegionTypes ?? ["caption"],
    translate: config?.translateRegionTypes ?? ["caption"],
    inpaint: config?.inpaintRegionTypes ?? ["caption"],
  };

  const [editedOcr, setEditedOcr] = useState("");
  const [editedType, setEditedType] = useState<RegionType>(region?.regionType ?? "bubble");

  useEffect(() => {
    if (completed.has("ocr")) {
      api.getArtifactJson<OcrResponse>(pageId, "ocr").then((d) => {
        if (d.texts[regionIndex]) setEditedOcr(d.texts[regionIndex].text);
      }).catch(() => {});
    }
  }, [pageId, regionIndex, completed, ocrVersion]);

  useEffect(() => {
    if (region) setEditedType(region.regionType);
  }, [region?.regionType]);

  const handleTypeChange = (type: RegionType) => {
    setEditedType(type);
    const updated = [...regions];
    updated[regionIndex] = { ...region, regionType: type };
    onRegionsChange(updated);
  };

  const handleDelete = () => {
    const updated = regions.filter((_, i) => i !== regionIndex);
    onRegionsChange(updated);
    onClose();
  };

  // True when this stage is enabled for *this* region — override wins if set, else type default.
  const isRoutedForStage = (stage: RoutingStage): boolean => {
    const override = region.routing?.[stage];
    if (override !== undefined) return override;
    return stageDefaults[stage].includes(region.regionType);
  };

  const setStageRouting = (stage: RoutingStage, next: boolean) => {
    const newRouting: RegionRouting = { ...(region.routing ?? {}), [stage]: next };
    const updated = [...regions];
    updated[regionIndex] = { ...region, routing: newRouting };
    onRegionsChange(updated);
  };

  const resetRouting = () => {
    const updated = [...regions];
    updated[regionIndex] = { ...region, routing: null };
    onRegionsChange(updated);
  };

  const hasRoutingOverride = region.routing != null && Object.keys(region.routing).length > 0;

  const handleSave = async () => {
    try {
      await api.updateRegions(pageId, regions);
      toast("Regions saved", "success");
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  if (!region) return null;

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-semibold uppercase text-neutral-400">Region {regionIndex + 1}</h3>
        <button onClick={onClose} className="text-neutral-500 hover:text-white">x</button>
      </div>

      <div>
        <label className="mb-1 block text-xs text-neutral-400">Type</label>
        <select value={editedType} onChange={(e) => handleTypeChange(e.target.value as RegionType)}
          className="w-full rounded bg-neutral-700 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500">
          <option value="bubble">Bubble</option>
          <option value="caption">Caption</option>
          <option value="sfx">SFX</option>
        </select>
      </div>

      <div>
        <label className="mb-1 block text-xs text-neutral-400">
          Confidence: {(region.confidence * 100).toFixed(0)}%
        </label>
      </div>

      <div className="space-y-1">
        <div className="flex items-center justify-between">
          <label className="text-xs text-neutral-400">Routing</label>
          {hasRoutingOverride && (
            <button onClick={resetRouting} className="text-[10px] text-neutral-500 hover:text-neutral-300">
              use type defaults
            </button>
          )}
        </div>
        <div className="flex gap-3">
          {ROUTING_STAGES.map((stage) => {
            const override = region.routing?.[stage];
            const checked = isRoutedForStage(stage);
            const isOverridden = override !== undefined;
            return (
              <label key={stage} className="flex items-center gap-1 text-xs capitalize">
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={(e) => setStageRouting(stage, e.target.checked)}
                  className="accent-blue-500"
                />
                <span className={isOverridden ? "text-blue-300" : "text-neutral-300"}>{stage}</span>
              </label>
            );
          })}
        </div>
      </div>

      {completed.has("ocr") && (
        <div>
          <label className="mb-1 block text-xs text-neutral-400">OCR Text</label>
          <textarea value={editedOcr} onChange={(e) => setEditedOcr(e.target.value)} rows={3}
            className="w-full rounded bg-neutral-700 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500" />
        </div>
      )}

      {region.fontHints && (
        <div className="space-y-1 text-xs text-neutral-400">
          <div>Font size: {region.fontHints.fontSize.toFixed(1)}</div>
          <div>Direction: {region.fontHints.direction}</div>
          <div>Color: rgb({region.fontHints.textColor.join(", ")})</div>
        </div>
      )}

      {completed.has("translate") && (
        <TextStylePanel pageId={pageId} regionIndex={regionIndex} />
      )}

      <div className="flex gap-2 pt-2">
        <button onClick={handleSave} className="rounded bg-blue-600 px-3 py-1.5 text-xs hover:bg-blue-700">Save Regions</button>
        <button onClick={handleDelete} className="rounded bg-red-700 px-3 py-1.5 text-xs hover:bg-red-800">Delete</button>
      </div>
    </div>
  );
}
