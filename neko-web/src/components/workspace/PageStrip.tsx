/**
 * PageStrip — the workspace's left rail listing every page in this chapter
 * as a small vertical-aspect card with stage progress dots underneath.
 *
 * Clicking a card navigates to that page's workspace. A hover ✕ on each
 * card fires `onDelete(serverPageId, pageNumber)` when provided.
 */

import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { libraryDb, type Page } from "../../db/libraryDb";
import { api } from "../../api/client";
import type { PipelineStage } from "../../api/types";
import SectionLabel from "../shared/SectionLabel";
import ProgressDots from "../shared/ProgressDots";
import PageThumb from "../shared/PageThumb";

interface Props {
  chapterId: string | null;
  currentPageId: string;
  /** Bump this to force a re-fetch (e.g. after deleting a page). */
  refreshTick?: number;
  onDelete?: (serverPageId: string, pageNumber: number) => void;
}

interface Row { pageId: string; sortOrder: number; completedStages: PipelineStage[]; }

export default function PageStrip({ chapterId, currentPageId, refreshTick = 0, onDelete }: Props) {
  const [rows, setRows] = useState<Row[]>([]);
  const navigate = useNavigate();

  useEffect(() => {
    if (!chapterId) return;
    let cancelled = false;
    (async () => {
      const db = await libraryDb();
      const list: Page[] = await db.getAllFromIndex("pages", "by-chapter", chapterId);
      list.sort((a, b) => a.sortOrder - b.sortOrder);
      const detailed = await Promise.all(
        list.map(async (p) => {
          try {
            const d = await api.getPage(p.serverPageId);
            return { pageId: p.serverPageId, sortOrder: p.sortOrder, completedStages: d.completedStages as PipelineStage[] };
          } catch {
            return { pageId: p.serverPageId, sortOrder: p.sortOrder, completedStages: [] as PipelineStage[] };
          }
        }),
      );
      if (!cancelled) setRows(detailed);
    })();
    return () => { cancelled = true; };
  }, [chapterId, refreshTick]);

  return (
    <aside className="border-r border-ink-3/20 px-3.5 py-4 flex flex-col min-h-0 w-[108px]">
      <div className="flex items-baseline justify-between mb-3">
        <SectionLabel>pages</SectionLabel>
        <span className="font-serif italic text-[10px] text-ink-3">{rows.length}</span>
      </div>
      <div className="flex flex-col gap-[7px] overflow-y-auto flex-1 min-h-0 pr-0.5">
        {rows.map((r) => {
          const sel = r.pageId === currentPageId;
          const pageNumber = r.sortOrder + 1;
          return (
            <div
              key={r.pageId}
              className={`group relative aspect-[2/3] overflow-hidden rounded-[2px] transition-colors ${
                sel
                  ? "bg-page border-[1.5px] border-hanko"
                  : "bg-paper-dk border border-ink-3/30 hover:border-ink-3"
              }`}
            >
              <button
                type="button"
                onClick={() => navigate(`/workspace/${r.pageId}`)}
                className="absolute inset-0 cursor-pointer bg-transparent border-0 p-0"
                aria-label={`Open page ${pageNumber}`}
              />
              <div className="absolute inset-0 pointer-events-none">
                <PageThumb pageId={r.pageId} />
              </div>
              <span
                className={`absolute top-1 left-1 px-1 rounded-sm font-serif italic text-[10px] bg-paper/85 pointer-events-none ${
                  sel ? "text-hanko font-semibold" : "text-ink-3"
                }`}
              >
                {String(pageNumber).padStart(3, "0")}
              </span>
              <div className="absolute bottom-1 left-1 right-1 flex bg-paper/85 rounded-sm px-1 py-0.5 pointer-events-none">
                <ProgressDots done={r.completedStages} size={4} gap={2} />
              </div>
              {onDelete && (
                <button
                  type="button"
                  aria-label={`Delete page ${pageNumber}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onDelete(r.pageId, pageNumber);
                  }}
                  className="absolute top-1 right-1 w-5 h-5 rounded-full bg-paper/90 border border-ink-3/30 flex items-center justify-center font-serif text-ink-2 text-[11px] leading-none cursor-pointer opacity-0 group-hover:opacity-100 hover:bg-hanko hover:text-page hover:border-hanko transition-opacity"
                >
                  ×
                </button>
              )}
            </div>
          );
        })}
      </div>
    </aside>
  );
}
