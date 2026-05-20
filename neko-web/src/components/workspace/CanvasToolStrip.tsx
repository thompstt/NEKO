/**
 * CanvasToolStrip — the small floating tool palette anchored to the canvas
 * top-left. Pan / Draw / Type, divider, zoom in/out/fit.
 *
 * Reads the tool from `workspaceStore` (existing zustand store). Clicking a
 * tool dispatches the corresponding setter.
 */

import { useWorkspaceStore } from "../../stores/workspaceStore";
import { cn } from "../../util/cn";

type Tool = "pan" | "draw" | "type";
const TOOLS: { id: Tool; label: string; hint: string }[] = [
  { id: "pan", label: "V", hint: "pan" },
  { id: "draw", label: "D", hint: "draw" },
  { id: "type", label: "T", hint: "type" },
];

export default function CanvasToolStrip() {
  const tool = useWorkspaceStore((s) => s.tool ?? "pan") as Tool;
  const setTool = useWorkspaceStore((s) => s.setTool);
  const zoomIn = useWorkspaceStore((s) => s.zoomIn);
  const zoomOut = useWorkspaceStore((s) => s.zoomOut);
  const fitPage = useWorkspaceStore((s) => s.fitPage);

  return (
    <div className="absolute left-6 top-6 flex flex-col gap-1 bg-cream border border-ink-3/20 rounded-[3px] p-1 shadow-[0_4px_12px_rgba(60,40,20,0.12)]">
      {TOOLS.map((t) => (
        <ToolBtn key={t.id} active={tool === t.id} onClick={() => setTool?.(t.id)} title={t.hint}>
          {t.label}
        </ToolBtn>
      ))}
      <span className="h-px bg-ink-3/20 mx-1 my-0.5" />
      <ToolBtn onClick={zoomIn} title="zoom in">+</ToolBtn>
      <ToolBtn onClick={zoomOut} title="zoom out">−</ToolBtn>
      <ToolBtn onClick={fitPage} title="fit page">◐</ToolBtn>
    </div>
  );
}

function ToolBtn({ active, children, ...rest }: React.ButtonHTMLAttributes<HTMLButtonElement> & { active?: boolean }) {
  return (
    <button
      {...rest}
      type="button"
      className={cn(
        "w-[30px] h-[30px] border-0 rounded-[2px] cursor-pointer font-serif text-[14px] font-semibold transition-colors",
        active ? "bg-ink text-page" : "bg-transparent text-ink hover:bg-paper-dk",
      )}
    >
      {children}
    </button>
  );
}
