/**
 * ShortcutsCard — `?` keyboard reference. Static content; renders a centered
 * card with four columns of shortcut bindings.
 *
 * Bindings should be sourced from a single registry — see HANDOFF.md
 * "Keyboard bindings" — so they stay in sync with the actual handlers.
 */

export const SHORTCUT_GROUPS: ReadonlyArray<{ title: string; items: ReadonlyArray<readonly [string, string]> }> = [
  {
    title: "Pipeline",
    items: [
      ["⌘↵", "Run all stages"],
      ["⌘D", "Run detect"],
      ["⌘O", "Run ocr"],
      ["⌘T", "Run translate"],
      ["⌘I", "Run inpaint"],
      ["⌘R", "Run render"],
      ["⌘⇧R", "Reset pipeline"],
    ],
  },
  {
    title: "Canvas",
    items: [
      ["V", "Pan tool"],
      ["D", "Draw region"],
      ["T", "Type / edit text"],
      ["+ / −", "Zoom"],
      ["F", "Fit page"],
      ["space", "Hold to pan"],
    ],
  },
  {
    title: "Region",
    items: [
      ["↑ ↓", "Cycle regions"],
      ["enter", "Edit selected"],
      ["1 / 2 / 3", "Set type · bubble / caption / sfx"],
      ["⌫", "Delete region"],
      ["⌘Z", "Undo"],
      ["⌘⇧Z", "Redo"],
    ],
  },
  {
    title: "Navigation",
    items: [
      ["⌘K", "Command palette"],
      ["⌘L", "Open library"],
      ["⌘,", "Open settings"],
      ["J / K", "Next / previous page"],
      ["?", "Show this card"],
    ],
  },
];

interface Props { open: boolean; onClose: () => void; }

export default function ShortcutsCard({ open, onClose }: Props) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center" style={{ background: "rgba(28,22,18,0.32)" }} onClick={onClose}>
      <div className="w-[760px] max-h-[90%] bg-page rounded-[3px] shadow-modal flex flex-col overflow-hidden" onClick={(e) => e.stopPropagation()}>
        <header className="px-7 pt-5 pb-4 border-b-2 border-ink flex justify-between items-start">
          <div>
            <span className="label-section">reference</span>
            <h2 className="font-serif text-[24px] font-semibold m-0 mt-1">Keyboard shortcuts</h2>
          </div>
          <button onClick={onClose} className="bg-transparent border-0 text-ink-3 font-serif text-[18px] cursor-pointer">✕</button>
        </header>
        <div className="p-7 overflow-y-auto flex-1 grid grid-cols-2 gap-8">
          {SHORTCUT_GROUPS.map((g) => (
            <section key={g.title}>
              <h3 className="font-serif text-[14px] font-semibold mt-0 mb-3 pb-1.5 border-b border-ink-3/20">{g.title}</h3>
              {g.items.map(([k, d]) => (
                <div key={k} className="flex items-center justify-between py-1.5 border-b border-ink-3/[0.07]">
                  <span className="font-serif text-[12px] text-ink-2">{d}</span>
                  <span className="font-mono text-[11px] text-ink px-2 py-0.5 border border-ink-3/40 rounded-[2px] bg-cream">{k}</span>
                </div>
              ))}
            </section>
          ))}
        </div>
      </div>
    </div>
  );
}
