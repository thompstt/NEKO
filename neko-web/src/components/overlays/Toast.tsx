/**
 * Toast — bottom-right notification stack.
 *
 * Variants: success / info / warn / error — each gets a colored 4px left-border
 * + a small kanji hanko-style chip on the left.
 */

import { useToastStore } from "../../stores/toastStore";
import HankoStamp from "../shared/HankoStamp";

type Kind = "success" | "info" | "warn" | "error";
const COLORS: Record<Kind, string> = {
  success: "var(--color-status-ok)",
  info: "var(--color-ink)",
  warn: "var(--color-status-warn)",
  error: "var(--color-hanko)",
};
const GLYPHS: Record<Kind, string> = {
  success: "完",
  info: "·",
  warn: "!",
  error: "断",
};

export default function Toast() {
  const toasts = useToastStore((s) => s.toasts);
  const dismiss = useToastStore((s) => s.dismiss);

  if (toasts.length === 0) return null;

  return (
    <div className="fixed bottom-4 right-4 flex flex-col gap-2.5 z-50 max-w-[380px]">
      {toasts.map((t) => {
        const kind = (t.type as Kind) ?? "info";
        return (
          <div
            key={t.id}
            onClick={() => dismiss(t.id)}
            className="flex items-start gap-3 w-[360px] bg-page rounded-[2px] px-3.5 py-3 cursor-pointer shadow-popover"
            style={{ border: `1px solid ${COLORS[kind]}55`, borderLeft: `4px solid ${COLORS[kind]}` }}
          >
            <HankoStamp glyph={GLYPHS[kind]} color={COLORS[kind]} size={26} />
            <div className="flex-1 min-w-0">
              <div className="font-serif text-[13px] font-semibold text-ink">{t.message}</div>
              {t.detail && <div className="font-serif italic text-[11px] text-ink-2 mt-0.5">{t.detail}</div>}
            </div>
            <button className="bg-transparent border-0 text-ink-3 font-serif text-[14px] cursor-pointer">✕</button>
          </div>
        );
      })}
    </div>
  );
}
