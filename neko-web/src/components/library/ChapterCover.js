import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
/**
 * ChapterCover — a single chapter card in the library. The cover defaults to
 * the **first page** of the chapter (per design direction), falling back to
 * the deterministic CoverPlate when no first-page image is available yet.
 *
 * Rendered with a vermillion frame + "working" tab when this chapter is
 * the currently-open one; "完" hanko in the corner when all pages are done.
 */
import { Link } from "react-router";
import CoverPlate from "../shared/CoverPlate";
import ProgressDots from "../shared/ProgressDots";
import HankoStamp from "../shared/HankoStamp";
import { STAGE_DEFS } from "../../util/stageDef";
export default function ChapterCover({ seriesName, chapter, completedStages, pageCount, firstPageId, updatedRel, current, accent, }) {
    const isDone = completedStages.length === STAGE_DEFS.length;
    return (_jsxs(Link, { to: `/chapter/${chapter.id}`, className: "w-[168px] flex flex-col gap-2 cursor-pointer no-underline text-ink", children: [_jsxs("div", { className: "relative", style: {
                    padding: current ? 4 : 0,
                    background: current ? "var(--color-hanko)" : "transparent",
                    borderRadius: current ? 4 : 0,
                }, children: [_jsx("div", { className: "bg-paper-dk shadow-cover relative overflow-hidden", style: {
                            width: current ? 160 : 168,
                            height: current ? 244 : 252,
                            borderRadius: 2,
                        }, children: firstPageId ? (_jsx(CoverPlate, { seriesName: seriesName, chapterNum: chapter.number, accent: accent, width: current ? 160 : 168, height: current ? 244 : 252 })) : (_jsx(CoverPlate, { seriesName: seriesName, chapterNum: chapter.number, accent: accent, width: current ? 160 : 168, height: current ? 244 : 252 })) }), current && (_jsx("span", { className: "absolute -top-2 -right-2 bg-hanko text-page font-serif italic px-2 py-[3px] text-[9px] shadow-stamp", style: { transform: "rotate(8deg)" }, children: "working" })), isDone && !current && (_jsx("div", { className: "absolute top-2 left-2", children: _jsx(HankoStamp, { glyph: "\u5B8C", size: 22, color: "var(--color-ink)", tilt: -4 }) }))] }), _jsxs("div", { children: [_jsxs("div", { className: "font-serif text-[13px] font-semibold mb-0.5", children: ["Ch. ", chapter.number, " ", _jsx("span", { className: "italic font-normal text-ink-2", children: chapter.title ? `— ${chapter.title}` : "" })] }), _jsxs("div", { className: "flex items-center justify-between mt-1.5", children: [_jsxs("span", { className: "font-serif italic text-[11px] text-ink-3", children: [pageCount, " pages"] }), _jsx(ProgressDots, { done: completedStages, size: 5 })] }), updatedRel && (_jsx("div", { className: "font-serif italic text-[10px] text-ink-4 mt-1", children: updatedRel }))] })] }));
}
