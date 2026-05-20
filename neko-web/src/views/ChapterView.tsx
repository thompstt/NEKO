/**
 * ChapterView — open one chapter and see all pages as a contact-sheet grid.
 * Sub-toolbar shows chapter aggregate progress (PipelineStamps · sm).
 *
 * New route: `/chapter/:chapterId`. The old app went Library → Workspace
 * directly; the Reader's Desk theme inserts this intermediate page-grid step.
 */

import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { libraryDb, type Chapter, type Page } from "../db/libraryDb";
import { api } from "../api/client";
import type { PipelineStage } from "../api/types";
import DeskHeader from "../components/shared/DeskHeader";
import SectionLabel from "../components/shared/SectionLabel";
import PipelineStamps from "../components/shared/PipelineStamps";
import InkButton from "../components/shared/InkButton";
import PageTile from "../components/library/PageTile";

interface PageDetail extends Page {
  completedStages: PipelineStage[];
}

export default function ChapterView() {
  const { chapterId } = useParams<{ chapterId: string }>();
  const [chapter, setChapter] = useState<Chapter | null>(null);
  const [seriesName, setSeriesName] = useState<string>("");
  const [pages, setPages] = useState<PageDetail[]>([]);

  useEffect(() => {
    if (!chapterId) return;
    let cancelled = false;
    (async () => {
      const db = await libraryDb();
      const ch = await db.get("chapters", chapterId);
      if (!ch || cancelled) return;
      setChapter(ch);
      const series = await db.get("series", ch.seriesId);
      if (cancelled) return;
      setSeriesName(series?.name ?? "");

      const list = await db.getAllFromIndex("pages", "by-chapter", chapterId);
      list.sort((a, b) => a.sortOrder - b.sortOrder);
      const detailed = await Promise.all(
        list.map(async (p) => {
          try {
            const detail = await api.getPage(p.serverPageId);
            return { ...p, completedStages: detail.completedStages as PipelineStage[] };
          } catch {
            return { ...p, completedStages: [] as PipelineStage[] };
          }
        }),
      );
      if (cancelled) return;
      setPages(detailed);
    })();
    return () => { cancelled = true; };
  }, [chapterId]);

  if (!chapter) return null;

  const aggregate = new Set<PipelineStage>();
  pages.forEach((p) => p.completedStages.forEach((s) => aggregate.add(s)));

  const completedCount = pages.filter((p) => p.completedStages.length === 5).length;
  const inFlightCount = pages.filter((p) => p.completedStages.length > 0 && p.completedStages.length < 5).length;

  return (
    <div className="bg-desk h-full flex flex-col font-sans text-ink">
      <DeskHeader
        section="Library"
        crumbs={[
          { label: seriesName, to: "/" },
          { label: `Chapter ${chapter.number}${chapter.title ? ` — ${chapter.title}` : ""}`, italic: true },
        ]}
        right={
          <>
            <InkButton variant="ghost" small>Upload pages</InkButton>
            <InkButton variant="primary">Open workspace</InkButton>
          </>
        }
      />

      <div className="px-10 pt-5 pb-4 border-b border-ink-3/15 flex items-end justify-between gap-6">
        <div className="min-w-0">
          <h1 className="font-serif text-[28px] font-semibold m-0">
            Chapter {chapter.number}{" "}
            <span className="italic font-normal text-ink-2">{chapter.title ? `— ${chapter.title}` : ""}</span>
          </h1>
          <div className="font-serif italic text-ink-2 text-[13px] mt-1.5">
            {pages.length} pages · {completedCount} translated · {inFlightCount} in flight
          </div>
        </div>

        <div className="flex flex-col items-end gap-2">
          <SectionLabel>chapter progress</SectionLabel>
          <PipelineStamps done={[...aggregate]} active={null} size="sm" />
        </div>
      </div>

      <main className="px-10 pt-6 pb-15 overflow-auto flex-1">
        <div className="grid gap-6" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(170px, 1fr))" }}>
          {pages.map((p) => (
            <PageTile
              key={p.id}
              pageId={p.serverPageId}
              pageNumber={p.sortOrder + 1}
              completedStages={p.completedStages}
            />
          ))}
          <UploadTile />
        </div>
      </main>
    </div>
  );
}

function UploadTile() {
  return (
    <button
      className="aspect-[2/3] border-[1.5px] border-dashed border-ink-3/40 rounded-[2px] flex flex-col items-center justify-center gap-2 text-ink-3 cursor-pointer bg-transparent hover:bg-cream transition-colors"
    >
      <span className="font-serif italic text-[28px] leading-none text-ink-2">↑</span>
      <span className="font-serif italic text-[12px]">drop pages</span>
      <span className="font-serif italic text-[10px] text-ink-4">or click to upload</span>
    </button>
  );
}
