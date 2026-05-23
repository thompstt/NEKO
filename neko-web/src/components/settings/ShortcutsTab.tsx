/**
 * ShortcutsTab — settings-page reference for keyboard shortcuts.
 * Mirrors the content of the floating `?` ShortcutsCard so users who land
 * here from the left nav see the same bindings.
 */

import { SHORTCUT_GROUPS } from "../overlays/ShortcutsCard";

export default function ShortcutsTab() {
  return (
    <div className="grid grid-cols-2 gap-x-10 gap-y-7 max-w-[760px]">
      {SHORTCUT_GROUPS.map((g) => (
        <section key={g.title}>
          <h3 className="font-serif text-[14px] font-semibold mt-0 mb-3 pb-1.5 border-b border-ink-3/20">
            {g.title}
          </h3>
          {g.items.map(([k, d]) => (
            <div
              key={k}
              className="flex items-center justify-between py-1.5 border-b border-ink-3/[0.07]"
            >
              <span className="font-serif text-[12px] text-ink-2">{d}</span>
              <span className="font-mono text-[11px] text-ink px-2 py-0.5 border border-ink-3/40 rounded-[2px] bg-cream">
                {k}
              </span>
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}
