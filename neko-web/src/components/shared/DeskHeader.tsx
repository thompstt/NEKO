/**
 * DeskHeader — the top bar that appears on every screen.
 * Wordmark + section label + breadcrumb on the left, a slot on the right.
 *
 * Replaces the old `<NavBar />` from the dark theme. The right slot is
 * where the workspace puts its PipelineStamps row; library / settings put
 * search + actions there.
 */

import { Link } from "react-router";
import { cn } from "../../util/cn";

export interface Crumb {
  label: React.ReactNode;
  italic?: boolean;
  muted?: boolean;
  to?: string;
}

interface Props {
  section?: string;
  crumbs?: Crumb[];
  right?: React.ReactNode;
}

export default function DeskHeader({ section, crumbs = [], right }: Props) {
  return (
    <header className="flex items-end justify-between px-10 pt-[22px] pb-4 border-b border-ink-3/20 shrink-0">
      <div className="flex items-baseline gap-[22px] min-w-0">
        <Link to="/" className="font-serif text-[28px] font-semibold tracking-[0.06em] text-ink shrink-0 no-underline">
          NEKO<span className="text-hanko">.</span>
        </Link>
        {section && (
          <span className="font-serif italic text-[14px] text-ink-2 shrink-0">{section}</span>
        )}
        {crumbs.length > 0 && (
          <div className="flex items-baseline gap-2 min-w-0 overflow-hidden whitespace-nowrap">
            {crumbs.map((c, i) => (
              <span key={i} className="flex items-baseline gap-2">
                {i > 0 && <span className="text-ink-3">·</span>}
                {c.to ? (
                  <Link to={c.to} className={cn("font-serif text-[14px]", c.muted ? "text-ink-3" : "text-ink-2", c.italic && "italic")}>
                    {c.label}
                  </Link>
                ) : (
                  <span className={cn("font-serif text-[14px]", c.muted ? "text-ink-3" : "text-ink-2", c.italic && "italic")}>
                    {c.label}
                  </span>
                )}
              </span>
            ))}
          </div>
        )}
      </div>
      <div className="flex items-center gap-3.5">
        {right}
        <Link
          to="/settings"
          aria-label="Settings"
          title="Settings"
          className="font-serif text-[20px] leading-none text-ink-3 hover:text-ink no-underline cursor-pointer select-none"
        >
          ⚙
        </Link>
      </div>
    </header>
  );
}
