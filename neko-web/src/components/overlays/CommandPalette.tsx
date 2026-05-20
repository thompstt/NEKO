/**
 * CommandPalette — ⌘K palette. Searches across actions, navigation,
 * and provider swap commands. Reads from `useCommandRegistry` (NEW
 * store, see HANDOFF.md "Command registry" for the data shape).
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { cn } from "../../util/cn";

export interface Command {
  id: string;
  group: string;
  icon: string;        // kanji or unicode
  title: string;
  kbd?: string;        // displayed shortcut like "⌘↵"
  run: () => void;
}

interface Props {
  open: boolean;
  commands: Command[];
  onClose: () => void;
}

export default function CommandPalette({ open, commands, onClose }: Props) {
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const filtered = useMemo(
    () => commands.filter((c) => c.title.toLowerCase().includes(query.toLowerCase()) || c.group.toLowerCase().includes(query.toLowerCase())),
    [commands, query],
  );

  // Group by category preserving order.
  const grouped = useMemo(() => {
    const map = new Map<string, Command[]>();
    filtered.forEach((c) => { (map.get(c.group) ?? map.set(c.group, []).get(c.group)!).push(c); });
    return [...map.entries()];
  }, [filtered]);

  useEffect(() => {
    if (open) inputRef.current?.focus();
    setActiveIdx(0);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); onClose(); return; }
      if (e.key === "ArrowDown") { e.preventDefault(); setActiveIdx((i) => Math.min(filtered.length - 1, i + 1)); }
      if (e.key === "ArrowUp") { e.preventDefault(); setActiveIdx((i) => Math.max(0, i - 1)); }
      if (e.key === "Enter")    { e.preventDefault(); filtered[activeIdx]?.run(); onClose(); }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [open, filtered, activeIdx, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-[90px]" style={{ background: "rgba(28,22,18,0.32)" }} onClick={onClose}>
      <div
        className="w-[560px] max-h-[480px] bg-page rounded-[3px] shadow-modal flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-4.5 py-3.5 border-b-2 border-ink flex items-center gap-3">
          <span className="font-serif italic text-ink-3 text-[14px]">⌕</span>
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="flex-1 border-0 outline-none bg-transparent font-serif text-[18px] text-ink"
            placeholder="Type a command…"
          />
          <span className="font-mono text-[10px] text-ink-3 px-1.5 py-0.5 border border-ink-3/40 rounded-[2px]">esc</span>
        </div>

        <div className="overflow-y-auto flex-1 py-2">
          {grouped.map(([group, items]) => (
            <div key={group} className="py-1">
              <div className="px-4.5 py-1 label-section">{group}</div>
              {items.map((c) => {
                const idx = filtered.indexOf(c);
                const selected = idx === activeIdx;
                return (
                  <button
                    key={c.id}
                    onMouseEnter={() => setActiveIdx(idx)}
                    onClick={() => { c.run(); onClose(); }}
                    className={cn(
                      "flex items-center gap-3 w-full text-left py-2 px-4.5 cursor-pointer border-l-2",
                      selected ? "bg-gradient-to-r from-hanko-soft to-transparent border-l-hanko" : "border-l-transparent hover:bg-cream",
                    )}
                  >
                    <span className={cn("w-[22px] h-[22px] flex items-center justify-center font-serif-ja text-[13px]", selected ? "text-hanko" : "text-ink-3")}>
                      {c.icon}
                    </span>
                    <span className={cn("flex-1 font-serif text-[14px]", selected ? "text-ink" : "text-ink-2")}>{c.title}</span>
                    {c.kbd && <span className="font-mono text-[10px] text-ink-3 px-1.5 py-0.5 border border-ink-3/30 rounded-[2px]">{c.kbd}</span>}
                  </button>
                );
              })}
            </div>
          ))}
        </div>

        <div className="px-4 py-2 border-t border-ink-3/15 bg-cream flex justify-between font-serif italic text-[11px] text-ink-3">
          <span>{filtered.length} matches</span>
          <span>↑↓ navigate · ↵ select · ⌘K close</span>
        </div>
      </div>
    </div>
  );
}
