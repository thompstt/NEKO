/**
 * SettingsShell — left-rail navigation + content area shared by all settings tabs.
 * Each tab renders inside `children`. The active tab is determined by the
 * `:tab` route param in SettingsView.
 */

import { Link, useParams } from "react-router";
import DeskHeader from "../shared/DeskHeader";
import SectionLabel from "../shared/SectionLabel";
import { cn } from "../../util/cn";

interface NavItem { id: string; label: string; }
const NAV: NavItem[] = [
  { id: "server",      label: "Server" },
  { id: "models",      label: "Models" },
  { id: "translation", label: "Translation" },
  { id: "routing",     label: "Routing defaults" },
  { id: "export",      label: "Export" },
  { id: "shortcuts",   label: "Shortcuts" },
];

interface Props {
  title: string;
  description: string;
  children: React.ReactNode;
}

export default function SettingsShell({ title, description, children }: Props) {
  const { tab = "server" } = useParams<{ tab?: string }>();
  const active = NAV.find((n) => n.id === tab) ?? NAV[0];

  return (
    <div className="bg-desk h-full flex flex-col font-sans text-ink">
      <DeskHeader section="Settings" crumbs={[{ label: active.label, italic: true }]} />
      <div className="grid flex-1 min-h-0" style={{ gridTemplateColumns: "200px 1fr" }}>
        <aside className="border-r border-ink-3/20 px-4 pt-5">
          <SectionLabel className="block mb-3.5">settings</SectionLabel>
          {NAV.map((n) => (
            <Link
              key={n.id}
              to={`/settings/${n.id}`}
              className={cn(
                "block py-2 px-3 rounded-[2px] font-serif text-[14px] mb-0.5 cursor-pointer border-l-2 transition-colors no-underline",
                n.id === active.id
                  ? "text-ink font-semibold not-italic border-l-hanko bg-gradient-to-r from-hanko-soft to-transparent"
                  : "text-ink-2 italic border-l-transparent hover:bg-cream",
              )}
            >
              {n.label}
            </Link>
          ))}
        </aside>
        <main className="px-10 pt-7 pb-15 overflow-auto">
          <header className="mb-[26px] pb-3.5 border-b border-ink-3/15">
            <h1 className="font-serif text-[28px] font-semibold m-0">{title}</h1>
            <p className="font-serif italic text-ink-2 text-[14px] mt-2 mb-0 max-w-[520px]">{description}</p>
          </header>
          {children}
        </main>
      </div>
    </div>
  );
}
