/**
 * RegionContextMenu — right-click menu on a canvas region. Floats at the
 * click coordinates; closes on outside click or escape.
 */

import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { cn } from "../../util/cn";

export interface RegionMenuItem {
  id: string;
  icon: string;       // kanji or unicode
  label: string;
  sub?: string;
  kbd?: string;
  active?: boolean;
  danger?: boolean;
  onClick: () => void;
}

interface Props {
  x: number;            // viewport coords
  y: number;
  items: Array<RegionMenuItem | "divider">;
  onClose: () => void;
}

export default function RegionContextMenu({ x, y, items, onClose }: Props) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onDoc = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) onClose(); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    setTimeout(() => document.addEventListener("mousedown", onDoc), 0);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  return createPortal(
    <div
      ref={ref}
      className="fixed z-50 w-[240px] bg-page rounded-[3px] border border-ink-3/20 shadow-popover py-1"
      style={{ top: y, left: x }}
    >
      {items.map((it, i) => {
        if (it === "divider") return <div key={i} className="h-px bg-ink-3/15 my-1" />;
        return (
          <button
            key={it.id}
            onClick={() => { it.onClick(); onClose(); }}
            className={cn(
              "flex items-center gap-2.5 w-full text-left py-1.5 px-3.5 cursor-pointer transition-colors border-0 bg-transparent",
              it.active && "bg-gradient-to-r from-hanko-soft to-transparent",
              !it.active && "hover:bg-cream",
            )}
          >
            <span
              className="w-[18px] h-[18px] flex items-center justify-center font-serif-ja text-[13px]"
              style={{ color: it.danger ? "var(--color-hanko)" : it.active ? "var(--color-hanko)" : "var(--color-ink-3)" }}
            >{it.icon}</span>
            <div className="flex-1">
              <div className="font-serif text-[13px]" style={{ color: it.danger ? "var(--color-hanko)" : "var(--color-ink)" }}>{it.label}</div>
              {it.sub && <div className="font-serif italic text-[10px] text-ink-3">{it.sub}</div>}
            </div>
            {it.kbd && <span className="font-mono text-[10px] text-ink-3 px-1 py-px border border-ink-3/30 rounded-[2px]">{it.kbd}</span>}
          </button>
        );
      })}
    </div>,
    document.body,
  );
}
