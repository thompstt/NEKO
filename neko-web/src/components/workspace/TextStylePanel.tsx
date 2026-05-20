import { useEffect, useState } from "react";
import { useEditorStore } from "../../stores/editorStore";
import { usePipelineStore } from "../../stores/pipelineStore";
import { api } from "../../api/client";
import { FONTS, DEFAULT_FONT } from "../../fonts";
import type { TextOverride, TranslationResponse } from "../../api/types";

interface Props {
  pageId: string;
  regionIndex: number;
}

export default function TextStylePanel({ pageId, regionIndex }: Props) {
  const override = useEditorStore((s) => s.overrides[regionIndex]);
  const setOverride = useEditorStore((s) => s.setOverride);
  const completed = usePipelineStore((s) => s.completedStages);

  const [baseText, setBaseText] = useState("");

  useEffect(() => {
    if (completed.has("translate")) {
      api.getArtifactJson<TranslationResponse>(pageId, "translate").then((d) => {
        if (d.translations[regionIndex]) {
          setBaseText(d.translations[regionIndex].translatedText);
        }
      }).catch(() => {});
    }
  }, [pageId, regionIndex, completed]);

  const text = override?.text ?? baseText;
  const fontFamily = override?.fontFamily ?? DEFAULT_FONT;
  const fontSize = override?.fontSize ?? 0;
  const fontWeight = override?.fontWeight ?? "normal";
  const fontColor = override?.fontColor ?? "#000000";
  const strokeColor = override?.strokeColor ?? "#ffffff";
  const strokeWidth = override?.strokeWidth ?? 0;
  const alignment = override?.alignment ?? "center";
  const lineSpacing = override?.lineSpacing ?? 1.1;

  const update = (patch: Partial<TextOverride>) => {
    setOverride({
      regionIndex,
      text: override?.text,
      fontFamily: override?.fontFamily,
      fontSize: override?.fontSize,
      fontWeight: override?.fontWeight,
      fontColor: override?.fontColor,
      strokeColor: override?.strokeColor,
      strokeWidth: override?.strokeWidth,
      alignment: override?.alignment,
      lineSpacing: override?.lineSpacing,
      offsetX: override?.offsetX,
      offsetY: override?.offsetY,
      ...patch,
    });
  };

  return (
    <div className="space-y-3">
      <h3 className="text-xs font-semibold uppercase text-neutral-400">Text Style</h3>

      {/* Translation text */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">Text</label>
        <textarea
          value={text}
          onChange={(e) => update({ text: e.target.value })}
          rows={3}
          className="w-full rounded bg-neutral-700 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        />
      </div>

      {/* Font family */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">Font</label>
        <select
          value={fontFamily}
          onChange={(e) => update({ fontFamily: e.target.value })}
          className="w-full rounded bg-neutral-700 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        >
          {FONTS.map((f) => (
            <option key={f.family} value={f.family} style={{ fontFamily: f.family }}>
              {f.label}
            </option>
          ))}
        </select>
      </div>

      {/* Font size */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">
          Size {fontSize === 0 ? "(auto)" : `${fontSize}px`}
        </label>
        <input
          type="range"
          min={0}
          max={72}
          value={fontSize}
          onChange={(e) => {
            const v = parseInt(e.target.value);
            update({ fontSize: v === 0 ? undefined : v });
          }}
          className="w-full"
        />
      </div>

      {/* Font weight */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">Weight</label>
        <select
          value={fontWeight}
          onChange={(e) => update({ fontWeight: e.target.value })}
          className="w-full rounded bg-neutral-700 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        >
          <option value="normal">Normal</option>
          <option value="bold">Bold</option>
          <option value="italic">Italic</option>
          <option value="bold italic">Bold Italic</option>
        </select>
      </div>

      {/* Color */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">Color</label>
        <div className="flex items-center gap-2">
          <input
            type="color"
            value={fontColor}
            onChange={(e) => update({ fontColor: e.target.value })}
            className="h-8 w-8 cursor-pointer rounded border border-neutral-600"
          />
          <span className="text-xs text-neutral-400">{fontColor}</span>
        </div>
      </div>

      {/* Outline */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">Outline</label>
        <div className="flex items-center gap-2">
          <input
            type="color"
            value={strokeColor}
            onChange={(e) => update({ strokeColor: e.target.value })}
            className="h-8 w-8 cursor-pointer rounded border border-neutral-600"
          />
          <span className="text-xs text-neutral-400">{strokeColor}</span>
        </div>
        <label className="mt-2 block text-xs text-neutral-400">
          Width {strokeWidth === 0 ? "(auto)" : `${strokeWidth}px`}
        </label>
        <input
          type="range"
          min={0}
          max={12}
          step={0.5}
          value={strokeWidth}
          onChange={(e) => {
            const v = parseFloat(e.target.value);
            update({ strokeWidth: v === 0 ? undefined : v });
          }}
          className="w-full"
        />
      </div>

      {/* Alignment */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">Alignment</label>
        <div className="flex gap-1">
          {(["left", "center", "right"] as const).map((a) => (
            <button
              key={a}
              onClick={() => update({ alignment: a })}
              className={`flex-1 rounded px-2 py-1 text-xs ${
                alignment === a ? "bg-blue-600" : "bg-neutral-700 hover:bg-neutral-600"
              }`}
            >
              {a.charAt(0).toUpperCase() + a.slice(1)}
            </button>
          ))}
        </div>
      </div>

      {/* Line spacing */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">
          Line Spacing: {lineSpacing.toFixed(1)}
        </label>
        <input
          type="range"
          min={0.8}
          max={2.0}
          step={0.1}
          value={lineSpacing}
          onChange={(e) => update({ lineSpacing: parseFloat(e.target.value) })}
          className="w-full"
        />
      </div>
    </div>
  );
}
