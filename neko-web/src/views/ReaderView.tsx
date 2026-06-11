import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { api } from "../api/client";
import { libraryDb } from "../db/libraryDb";
import {
  useReaderStore,
  fitZoomPct,
  activeWindow,
  type ReaderPageInfo,
} from "../stores/readerStore";
import ReaderHeader from "../components/reader/ReaderHeader";
import ReaderOptions from "../components/reader/ReaderOptions";
import ReaderPagesBar from "../components/reader/ReaderPagesBar";
import ReaderPage from "../components/reader/ReaderPage";

const TOP_ZONE = 64;
const BOTTOM_ZONE = 120;
const WINDOW_RADIUS = 3; // pages loaded on each side of the current page

export default function ReaderView() {
  const { pageId: pageIdParam } = useParams<{ pageId: string }>();
  const pageId = pageIdParam ?? "";
  const navigate = useNavigate();

  const scrollMode = useReaderStore((s) => s.scrollMode);
  const view = useReaderStore((s) => s.view);
  const fitMode = useReaderStore((s) => s.fitMode);
  const zoomPct = useReaderStore((s) => s.zoomPct);
  const setZoomPct = useReaderStore((s) => s.setZoomPct);
  const setFitMode = useReaderStore((s) => s.setFitMode);

  const [pages, setPages] = useState<ReaderPageInfo[]>([]);
  const [chapterTitle, setChapterTitle] = useState("Chapter");
  const [current, setCurrent] = useState(0);
  const [topVisible, setTopVisible] = useState(false);
  const [bottomVisible, setBottomVisible] = useState(false);
  const [containerSize, setContainerSize] = useState({ width: 800, height: 600 });
  const [refNatural, setRefNatural] = useState({ width: 0, height: 0 });
  const bottomPinned = useRef(false);
  const jumpRequested = useRef(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const pageRefs = useRef<(HTMLDivElement | null)[]>([]);

  // ---- Load chapter page list (derive chapter from entry page) ----
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const db = await libraryDb();
      const entry = (await db.getAllFromIndex("pages", "by-pageId", pageId))[0];
      if (!entry) return;
      const chapter = await db.get("chapters", entry.chapterId);
      if (chapter) {
        setChapterTitle(chapter.title ? chapter.title : `Chapter ${chapter.number}`);
      }
      const rows = (await db.getAllFromIndex("pages", "by-chapter", entry.chapterId)).sort(
        (a, b) => a.sortOrder - b.sortOrder,
      );
      const infos: ReaderPageInfo[] = await Promise.all(
        rows.map(async (r) => {
          let renderDone = false;
          try {
            const d = await api.getPage(r.serverPageId);
            renderDone = (d.completedStages ?? []).includes("render");
          } catch {
            // page detail unavailable -> treat as not rendered
          }
          return { pageId: r.serverPageId, sortOrder: r.sortOrder, renderDone };
        }),
      );
      if (cancelled) return;
      setPages(infos);
      const idx = infos.findIndex((p) => p.pageId === pageId);
      setCurrent(idx >= 0 ? idx : 0);
      jumpRequested.current = true; // scroll to the entry page on open (continuous)
    })();
    return () => {
      cancelled = true;
    };
  }, [pageId]);

  // ---- Track container size ----
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) =>
      setContainerSize({ width: e.contentRect.width, height: e.contentRect.height }),
    );
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // ---- Pointer-driven chrome reveal ----
  useEffect(() => {
    const onMove = (e: PointerEvent) => {
      setTopVisible(e.clientY <= TOP_ZONE);
      setBottomVisible(bottomPinned.current || e.clientY >= window.innerHeight - BOTTOM_ZONE);
    };
    window.addEventListener("pointermove", onMove);
    return () => window.removeEventListener("pointermove", onMove);
  }, []);

  // ---- Keyboard ----
  const go = useCallback(
    (delta: number) =>
      setCurrent((c) => Math.min(pages.length - 1, Math.max(0, c + delta))),
    [pages.length],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        navigate(-1);
        return;
      }
      if ((e.metaKey || e.ctrlKey) && (e.key === "=" || e.key === "+")) {
        e.preventDefault();
        setFitMode("actual");
        setZoomPct(zoomPct + 10);
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key === "-") {
        e.preventDefault();
        setFitMode("actual");
        setZoomPct(zoomPct - 10);
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key === "0") {
        e.preventDefault();
        setFitMode("fit-height");
        return;
      }
      if (scrollMode === "paged") {
        if (["ArrowRight", "ArrowDown", "PageDown", " "].includes(e.key)) {
          e.preventDefault();
          go(1);
        } else if (["ArrowLeft", "ArrowUp", "PageUp"].includes(e.key)) {
          e.preventDefault();
          go(-1);
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate, scrollMode, go, zoomPct, setZoomPct, setFitMode]);

  // ---- Continuous: observe pages to track the centered index ----
  useEffect(() => {
    if (scrollMode !== "continuous" || pages.length === 0) return;
    const root = scrollRef.current;
    if (!root) return;
    const io = new IntersectionObserver(
      (entries) => {
        let best: { idx: number; ratio: number } | null = null;
        for (const en of entries) {
          const idx = Number((en.target as HTMLElement).dataset.idx);
          if (!best || en.intersectionRatio > best.ratio) {
            best = { idx, ratio: en.intersectionRatio };
          }
        }
        if (best && best.ratio > 0) setCurrent(best.idx);
      },
      { root, threshold: [0.25, 0.5, 0.75] },
    );
    pageRefs.current.forEach((el) => el && io.observe(el));
    return () => io.disconnect();
  }, [scrollMode, pages.length]);

  // ---- Continuous: scroll to the current page only on a requested jump ----
  // (thumbnail/jump-input/open). Observer-driven `current` updates from free
  // scrolling must NOT scrollIntoView, or they'd yank the viewport.
  useEffect(() => {
    if (scrollMode !== "continuous") return;
    if (!jumpRequested.current) return;
    jumpRequested.current = false;
    pageRefs.current[current]?.scrollIntoView({ block: "start" });
  }, [current, scrollMode]);

  // ---- Effective display width (zoom applied uniformly) ----
  const effectiveZoom = useMemo(
    () => fitZoomPct(fitMode, containerSize, refNatural, zoomPct),
    [fitMode, containerSize, refNatural, zoomPct],
  );
  // Reflect a computed fit back into the store readout (so the % field updates).
  useEffect(() => {
    if (fitMode !== "actual" && effectiveZoom !== zoomPct && refNatural.width > 0) {
      setZoomPct(effectiveZoom);
    }
  }, [fitMode, effectiveZoom, zoomPct, refNatural.width, setZoomPct]);

  const displayWidth = refNatural.width > 0 ? (refNatural.width * effectiveZoom) / 100 : containerSize.width;

  const window_ = useMemo(
    () => activeWindow(current, pages.length, WINDOW_RADIUS),
    [current, pages.length],
  );

  // Latch the first measured page's natural size as the fit reference. Manga
  // pages in a chapter share dimensions, so all pages render at the same width;
  // differently-sized pages use this same reference by design (v1).
  const onNaturalSize = useCallback((size: { width: number; height: number }) => {
    setRefNatural((prev) => (prev.width === 0 ? size : prev));
  }, []);

  return (
    <div ref={containerRef} className="fixed inset-0 bg-ink overflow-hidden">
      <ReaderHeader
        title={chapterTitle}
        current={current}
        total={pages.length}
        visible={topVisible}
        onExit={() => navigate(-1)}
      />

      {scrollMode === "continuous" ? (
        <div ref={scrollRef} className="h-full overflow-y-auto py-8">
          <div className="flex flex-col items-center gap-6">
            {pages.map((p, i) => (
              <div key={p.pageId} data-idx={i} ref={(el) => { pageRefs.current[i] = el; }}>
                <ReaderPage
                  page={p}
                  view={view}
                  active={window_.has(i)}
                  displayWidth={displayWidth}
                  onNaturalSize={i === current ? onNaturalSize : undefined}
                />
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div className="h-full flex items-center justify-center overflow-auto">
          {pages[current] && (
            <ReaderPage
              page={pages[current]}
              view={view}
              active
              displayWidth={displayWidth}
              onNaturalSize={onNaturalSize}
            />
          )}
          {/* prefetch neighbors (hidden) */}
          <div className="hidden">
            {[current - 1, current + 1]
              .filter((i) => i >= 0 && i < pages.length)
              .map((i) => (
                <ReaderPage key={pages[i].pageId} page={pages[i]} view={view} active displayWidth={1} />
              ))}
          </div>
        </div>
      )}

      <div
        className={`absolute bottom-0 left-0 right-0 z-30 transition-transform duration-150 ${
          bottomVisible ? "translate-y-0" : "translate-y-full"
        }`}
        onMouseEnter={() => {
          bottomPinned.current = true;
          setBottomVisible(true);
        }}
        onMouseLeave={() => {
          bottomPinned.current = false;
          setBottomVisible(false);
        }}
      >
        <div className="bg-ink/90 border-t border-paper/10">
          <ReaderOptions />
        </div>
        <ReaderPagesBar pages={pages} current={current} onJump={(i) => { jumpRequested.current = true; setCurrent(i); }} />
      </div>
    </div>
  );
}
