/**
 * App — top-level router. Replaces the old `App.tsx`.
 *
 * Routes:
 *   /                              Library
 *   /chapter/:chapterId            ChapterView (page grid)
 *   /workspace/:pageId             WorkspaceView
 *   /settings/:tab?                SettingsView (tab defaults to "server")
 *
 * Global overlays mount HERE so they overlay every view:
 *   - Toast stack
 *   - CommandPalette (toggled by ⌘K)
 *   - ShortcutsCard  (toggled by ?)
 *
 * The old NavBar is removed; navigation is via DeskHeader inside each view.
 */

import { Routes, Route } from "react-router";
import { useEffect, useState } from "react";

import LibraryView from "./views/LibraryView";
import ChapterView from "./views/ChapterView";
import WorkspaceView from "./views/WorkspaceView";
import SettingsView from "./views/SettingsView";

import Toast from "./components/overlays/Toast";
import CommandPalette, { type Command } from "./components/overlays/CommandPalette";
import ShortcutsCard from "./components/overlays/ShortcutsCard";

export default function App() {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);

  // Global keyboard bindings. Per-screen bindings stay on the screens.
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const cmd = e.metaKey || e.ctrlKey;
      if (cmd && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((o) => !o);
      } else if (e.key === "?") {
        if (!isEditableElement(e.target)) {
          e.preventDefault();
          setShortcutsOpen((o) => !o);
        }
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  return (
    <div className="h-full">
      <Routes>
        <Route path="/" element={<LibraryView />} />
        <Route path="/chapter/:chapterId" element={<ChapterView />} />
        <Route path="/workspace/:pageId" element={<WorkspaceView />} />
        <Route path="/settings/:tab?" element={<SettingsView />} />
      </Routes>

      <Toast />
      <CommandPalette open={paletteOpen} commands={buildCommands()} onClose={() => setPaletteOpen(false)} />
      <ShortcutsCard open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />
    </div>
  );
}

function isEditableElement(t: EventTarget | null): boolean {
  if (!(t instanceof HTMLElement)) return false;
  return t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable;
}

/**
 * Command registry. In production, move this to a `stores/commandStore.ts`
 * keyed by context (current route, selected region, etc.) so commands
 * become context-aware. See HANDOFF.md "Command registry".
 */
function buildCommands(): Command[] {
  return [
    { id: "run-all",    group: "actions",    icon: "▶", title: "Run all stages",           kbd: "⌘↵",  run: () => {} },
    { id: "re-tx",      group: "actions",    icon: "↻", title: "Re-run · translate",       kbd: "⌘T",  run: () => {} },
    { id: "re-ocr",     group: "actions",    icon: "↻", title: "Re-run · ocr",             kbd: "⌘O",  run: () => {} },
    { id: "reset",      group: "actions",    icon: "↺", title: "Reset pipeline for page",  kbd: "⌘⇧R", run: () => {} },
    { id: "next-page",  group: "navigate",   icon: "→", title: "Next page",                            run: () => {} },
    { id: "prev-page",  group: "navigate",   icon: "←", title: "Previous page",                        run: () => {} },
    { id: "library",    group: "navigate",   icon: "◇", title: "Open library",             kbd: "⌘L",  run: () => {} },
    { id: "swap-ocr",   group: "providers",  icon: "読", title: "Swap OCR → manga-ocr",                run: () => {} },
    { id: "swap-tx",    group: "providers",  icon: "訳", title: "Swap Translate → gpt-4o",             run: () => {} },
  ];
}
