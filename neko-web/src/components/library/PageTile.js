import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
/**
 * PageTile — one tile inside a chapter's page grid. Shows the page preview
 * (rendered -> inpainted -> original fallback), progress dots, and any review
 * sticky notes.
 *
 * Click -> navigate to the workspace for that page.
 * When `selectable`, click toggles selection instead.
 * Hover -> optional x affordance when `onDelete` is provided.
 */
import { Link } from "react-router";
import ProgressDots from "../shared/ProgressDots";
import HankoStamp from "../shared/HankoStamp";
import PageThumb from "../shared/PageThumb";
import { STAGE_DEFS } from "../../util/stageDef";
export default function PageTile({ pageId, pageNumber, completedStages, current, flagged, inReview, onDelete, selectable, selected, onToggle, }) {
    const isDone = completedStages.length === STAGE_DEFS.length;
    const inner = (_jsxs(_Fragment, { children: [_jsxs("div", { className: "relative", style: {
                    padding: current ? 3 : 0,
                    background: current ? "var(--color-hanko)" : "transparent",
                    borderRadius: current ? 3 : 0,
                }, children: [_jsxs("div", { className: "aspect-[2/3] bg-page shadow-cover relative overflow-hidden rounded-[2px]", children: [_jsx(PageThumb, { pageId: pageId, alt: `page ${pageNumber}`, className: "h-full object-cover" }), isDone && (_jsx("div", { className: "absolute bottom-2 right-2", children: _jsx(HankoStamp, { glyph: "\u5B8C", size: 30, tilt: -5 }) })), flagged && (_jsx("span", { className: "absolute top-2 right-2 px-2 py-[3px] text-[10px] italic font-serif shadow-stamp", style: { background: "var(--color-stickynote)", color: "var(--color-stickynote-ink)", transform: "rotate(6deg)" }, children: "review me" })), inReview && (_jsx("span", { className: "absolute bottom-2 left-2 bg-ink text-page font-serif italic text-[9px] px-1.5 py-[3px]", children: "in review" })), selectable && (_jsx("div", { className: "absolute top-2 left-2 z-10", children: _jsx("div", { className: `w-5 h-5 rounded-[2px] border-2 flex items-center justify-center transition-colors ${selected ? "bg-hanko border-hanko text-page" : "bg-page/80 border-ink-3/40"}`, children: selected && _jsx("span", { className: "text-[12px] font-bold", children: "\u2713" }) }) })), onDelete && !selectable && (_jsx("button", { type: "button", "aria-label": `Delete page ${pageNumber}`, onClick: (e) => {
                                    e.preventDefault();
                                    e.stopPropagation();
                                    onDelete(pageId, pageNumber);
                                }, className: "absolute top-1.5 right-1.5 w-6 h-6 rounded-full bg-paper/90 border border-ink-3/30 flex items-center justify-center font-serif text-ink-2 text-[14px] leading-none cursor-pointer opacity-0 group-hover:opacity-100 hover:bg-hanko hover:text-page hover:border-hanko transition-opacity", children: "x" }))] }), current && (_jsx("span", { className: "absolute -top-2 -right-2 bg-hanko text-page font-serif italic px-2 py-[3px] text-[9px] shadow-stamp", style: { transform: "rotate(8deg)" }, children: "open" }))] }), _jsxs("div", { className: "flex items-center justify-between px-0.5", children: [_jsxs("span", { className: `font-serif italic text-[12px] ${current ? "text-hanko font-semibold" : "text-ink-2"}`, children: ["p. ", String(pageNumber).padStart(3, "0")] }), _jsx(ProgressDots, { done: completedStages, size: 5 })] })] }));
    const className = "group flex flex-col gap-2 cursor-pointer relative text-ink no-underline";
    if (selectable) {
        return (_jsx("div", { className: className, onClick: () => onToggle?.(pageId), children: inner }));
    }
    return (_jsx(Link, { to: `/workspace/${pageId}`, className: className, children: inner }));
}
