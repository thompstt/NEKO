import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { useToastStore } from "../../stores/toastStore";
import { usePipelineStore } from "../../stores/pipelineStore";
import type { TextRegion, OcrResponse, TranslationResponse, RegionType } from "../../api/types";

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
  const toast = useToastStore((s) => s.show);

  const [editedOcr, setEditedOcr] = useState("");
  const [editedTranslation, setEditedTranslation] = useState("");
  const [editedType, setEditedType] = useState<RegionType>(region?.regionType ?? "bubble");

  useEffect(() => {
    if (completed.has("ocr")) {
      api.getArtifactJson<OcrResponse>(pageId, "ocr").then((d) => {
        if (d.texts[regionIndex]) setEditedOcr(d.texts[regionIndex].text);
      }).catch(() => {});
    }
    if (completed.has("translate")) {
      api.getArtifactJson<TranslationResponse>(pageId, "translate").then((d) => {
        if (d.translations[regionIndex]) {
          setEditedTranslation(d.translations[regionIndex].translatedText);
        }
      }).catch(() => {});
    }
  }, [pageId, regionIndex, completed]);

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

      {completed.has("ocr") && (
        <div>
          <label className="mb-1 block text-xs text-neutral-400">OCR Text</label>
          <textarea value={editedOcr} onChange={(e) => setEditedOcr(e.target.value)} rows={3}
            className="w-full rounded bg-neutral-700 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500" />
        </div>
      )}

      {completed.has("translate") && (
        <div>
          <label className="mb-1 block text-xs text-neutral-400">Translation</label>
          <textarea value={editedTranslation} onChange={(e) => setEditedTranslation(e.target.value)} rows={3}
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

      <div className="flex gap-2 pt-2">
        <button onClick={handleSave} className="rounded bg-blue-600 px-3 py-1.5 text-xs hover:bg-blue-700">Save Regions</button>
        <button onClick={handleDelete} className="rounded bg-red-700 px-3 py-1.5 text-xs hover:bg-red-800">Delete</button>
      </div>
    </div>
  );
}
