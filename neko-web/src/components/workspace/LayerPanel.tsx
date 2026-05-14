import { useEditorStore, LAYER_NAMES, type LayerName } from "../../stores/editorStore";

const LAYER_LABELS: Record<LayerName, string> = {
  original: "Original",
  inpaint: "Inpaint",
  detection: "Detection",
  mask: "Mask",
  text: "Text",
};

const LAYER_COLORS: Record<LayerName, string> = {
  original: "bg-neutral-500",
  inpaint: "bg-amber-500",
  detection: "bg-purple-500",
  mask: "bg-red-500",
  text: "bg-emerald-500",
};

export default function LayerPanel() {
  const layers = useEditorStore((s) => s.layers);
  const toggleLayer = useEditorStore((s) => s.toggleLayer);

  return (
    <div className="space-y-1">
      <h3 className="mb-2 text-xs font-semibold uppercase text-neutral-400">Layers</h3>
      {[...LAYER_NAMES].reverse().map((name) => (
        <button
          key={name}
          onClick={() => toggleLayer(name)}
          className={`flex w-full items-center gap-2 rounded px-2 py-1.5 text-xs transition-colors ${
            layers[name] ? "bg-neutral-700 text-white" : "bg-neutral-800 text-neutral-500"
          } hover:bg-neutral-600`}
        >
          <span className={`inline-block h-2 w-2 rounded-full ${layers[name] ? LAYER_COLORS[name] : "bg-neutral-600"}`} />
          {LAYER_LABELS[name]}
          <span className="ml-auto text-neutral-500">{layers[name] ? "ON" : "OFF"}</span>
        </button>
      ))}
    </div>
  );
}
