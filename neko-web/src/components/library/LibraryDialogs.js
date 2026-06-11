import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useEffect, useRef, useState } from "react";
import InkButton from "../shared/InkButton";
import { api } from "../../api/client";
function DialogShell({ open, onClose, children }) {
    if (!open)
        return null;
    return (_jsx("div", { className: "fixed inset-0 z-40 flex items-center justify-center bg-ink/45", onClick: onClose, children: _jsx("div", { className: "w-[420px] bg-page rounded-[3px] p-7 shadow-modal border border-ink-3/15", onClick: (e) => e.stopPropagation(), children: children }) }));
}
const inputClass = "mb-3 w-full bg-page border border-ink-3/40 rounded-[2px] px-3 py-2 font-serif text-[14px] text-ink outline-none focus:border-hanko";
export function CreateSeriesDialog({ open, onClose, onSubmit, }) {
    const [name, setName] = useState("");
    const [author, setAuthor] = useState("");
    const handleSubmit = () => {
        if (!name.trim())
            return;
        onSubmit(name.trim(), author.trim() || undefined);
        setName("");
        setAuthor("");
        onClose();
    };
    return (_jsxs(DialogShell, { open: open, onClose: onClose, children: [_jsx("h2", { className: "mb-1 font-serif text-[20px] font-semibold text-ink", children: "New series" }), _jsx("p", { className: "mb-5 font-serif italic text-[12px] text-ink-3", children: "A new shelf on the desk." }), _jsx("input", { className: inputClass, placeholder: "Series name", value: name, onChange: (e) => setName(e.target.value), autoFocus: true, onKeyDown: (e) => e.key === "Enter" && handleSubmit() }), _jsx("input", { className: inputClass, placeholder: "Author (optional)", value: author, onChange: (e) => setAuthor(e.target.value), onKeyDown: (e) => e.key === "Enter" && handleSubmit() }), _jsxs("div", { className: "flex justify-end gap-2 mt-4", children: [_jsx(InkButton, { variant: "ghost", small: true, onClick: onClose, children: "cancel" }), _jsx(InkButton, { variant: "primary", small: true, onClick: handleSubmit, children: "create" })] })] }));
}
export function EditSeriesDialog({ open, series, onClose, onSubmit, onRequestDelete, }) {
    const [name, setName] = useState("");
    const [author, setAuthor] = useState("");
    const [notes, setNotes] = useState("");
    const [sourceLanguage, setSourceLanguage] = useState("ja");
    const [targetLanguage, setTargetLanguage] = useState("en");
    // Reseed local state when the target series changes or the dialog reopens.
    useEffect(() => {
        if (!open || !series)
            return;
        setName(series.name);
        setAuthor(series.author ?? "");
        setNotes(series.notes ?? "");
        setSourceLanguage(series.sourceLanguage);
        setTargetLanguage(series.targetLanguage);
    }, [open, series]);
    if (!series)
        return null;
    const handleSubmit = () => {
        if (!name.trim())
            return;
        onSubmit({
            name: name.trim(),
            author: author.trim() || undefined,
            notes: notes.trim() || undefined,
            sourceLanguage: sourceLanguage.trim() || "ja",
            targetLanguage: targetLanguage.trim() || "en",
        });
        onClose();
    };
    return (_jsxs(DialogShell, { open: open, onClose: onClose, children: [_jsx("h2", { className: "mb-1 font-serif text-[20px] font-semibold text-ink", children: "Edit series" }), _jsx("p", { className: "mb-5 font-serif italic text-[12px] text-ink-3", children: "Update title, author, and translation languages." }), _jsx("input", { className: inputClass, placeholder: "Series name", value: name, onChange: (e) => setName(e.target.value), autoFocus: true }), _jsx("input", { className: inputClass, placeholder: "Author (optional)", value: author, onChange: (e) => setAuthor(e.target.value) }), _jsx("textarea", { className: `${inputClass} resize-none font-serif`, rows: 3, placeholder: "Notes (optional)", value: notes, onChange: (e) => setNotes(e.target.value) }), _jsxs("div", { className: "grid grid-cols-2 gap-2", children: [_jsx("input", { className: inputClass, placeholder: "Source language (e.g. ja)", value: sourceLanguage, onChange: (e) => setSourceLanguage(e.target.value) }), _jsx("input", { className: inputClass, placeholder: "Target language (e.g. en)", value: targetLanguage, onChange: (e) => setTargetLanguage(e.target.value) })] }), _jsxs("div", { className: "flex justify-between items-center mt-4", children: [_jsx("button", { type: "button", onClick: onRequestDelete, className: "bg-transparent border-0 font-serif italic text-[12px] text-hanko-dk hover:text-hanko cursor-pointer", children: "Delete series\u2026" }), _jsxs("div", { className: "flex gap-2", children: [_jsx(InkButton, { variant: "ghost", small: true, onClick: onClose, children: "cancel" }), _jsx(InkButton, { variant: "primary", small: true, onClick: handleSubmit, children: "save" })] })] })] }));
}
export function DeleteSeriesConfirmDialog({ open, series, onClose, onConfirm, }) {
    if (!series)
        return null;
    return (_jsxs(DialogShell, { open: open, onClose: onClose, children: [_jsx("h2", { className: "mb-1 font-serif text-[20px] font-semibold text-ink", children: "Delete series?" }), _jsxs("p", { className: "mb-5 font-serif italic text-[13px] text-ink-2 leading-relaxed", children: ["\u201C", series.name, "\u201D and all of its chapters and pages will be permanently deleted from your library and the server. This cannot be undone."] }), _jsxs("div", { className: "flex justify-end gap-2", children: [_jsx(InkButton, { variant: "ghost", small: true, onClick: onClose, children: "cancel" }), _jsx(InkButton, { variant: "hanko", small: true, onClick: onConfirm, children: "delete" })] })] }));
}
export function CreateChapterDialog({ open, onClose, onSubmit, }) {
    const [number, setNumber] = useState("1");
    const [title, setTitle] = useState("");
    const [url, setUrl] = useState("");
    const [resolving, setResolving] = useState(false);
    const [gallery, setGallery] = useState(null);
    const [urlError, setUrlError] = useState(null);
    // Track whether the user typed their own title so we don't clobber it.
    const titleTouched = useRef(false);
    // Sequence counter to discard stale in-flight resolves.
    const resolveSeq = useRef(0);
    // Reset everything when the dialog opens fresh.
    useEffect(() => {
        if (open) {
            setNumber("1");
            setTitle("");
            setUrl("");
            setGallery(null);
            setUrlError(null);
            setResolving(false);
            titleTouched.current = false;
        }
    }, [open]);
    // Debounced resolve when the URL changes.
    useEffect(() => {
        const trimmed = url.trim();
        if (!trimmed) {
            setGallery(null);
            setUrlError(null);
            setResolving(false);
            return;
        }
        setResolving(true);
        setUrlError(null);
        const handle = setTimeout(async () => {
            const seq = ++resolveSeq.current;
            try {
                const info = await api.resolveGallery(trimmed);
                if (seq !== resolveSeq.current)
                    return;
                setGallery({ galleryId: info.galleryId, title: info.title, pageCount: info.pageCount });
                setUrlError(null);
                if (!titleTouched.current && info.title)
                    setTitle(info.title);
            }
            catch (err) {
                if (seq !== resolveSeq.current)
                    return;
                setGallery(null);
                const status = err.status;
                setUrlError(status === 400 ? "Couldn't read that link" : "hitomi.la unreachable");
            }
            finally {
                if (seq === resolveSeq.current)
                    setResolving(false);
            }
        }, 500);
        return () => clearTimeout(handle);
    }, [url]);
    const handleSubmit = () => {
        const num = parseFloat(number);
        if (isNaN(num))
            return;
        onSubmit(num, title.trim() || undefined, gallery ? { galleryId: gallery.galleryId, pageCount: gallery.pageCount } : undefined);
        onClose();
    };
    return (_jsxs(DialogShell, { open: open, onClose: onClose, children: [_jsx("h2", { className: "mb-1 font-serif text-[20px] font-semibold text-ink", children: "New chapter" }), _jsx("p", { className: "mb-5 font-serif italic text-[12px] text-ink-3", children: "A new folder of pages to translate." }), _jsx("input", { className: inputClass, placeholder: "Chapter number", type: "number", step: "0.5", value: number, onChange: (e) => setNumber(e.target.value), autoFocus: true, onKeyDown: (e) => e.key === "Enter" && handleSubmit() }), _jsx("input", { className: inputClass, placeholder: "Title (optional)", value: title, onChange: (e) => { titleTouched.current = true; setTitle(e.target.value); }, onKeyDown: (e) => e.key === "Enter" && handleSubmit() }), _jsx("input", { className: inputClass, placeholder: "Source URL (optional \u2014 hitomi.la gallery)", value: url, onChange: (e) => setUrl(e.target.value), onKeyDown: (e) => e.key === "Enter" && handleSubmit() }), resolving && (_jsx("p", { className: "mb-3 -mt-1 font-serif italic text-[12px] text-ink-3", children: "Reading link\u2026" })), gallery && !resolving && (_jsxs("p", { className: "mb-3 -mt-1 font-serif italic text-[12px] text-ink-2", children: ["\"", gallery.title, "\" \u00B7 ", gallery.pageCount, " pages"] })), urlError && !resolving && (_jsx("p", { className: "mb-3 -mt-1 font-serif italic text-[12px] text-hanko-dk", children: urlError })), _jsxs("div", { className: "flex justify-end gap-2 mt-4", children: [_jsx(InkButton, { variant: "ghost", small: true, onClick: onClose, children: "cancel" }), _jsx(InkButton, { variant: "primary", small: true, onClick: handleSubmit, children: "create" })] })] }));
}
export function DeletePageConfirmDialog({ open, pageNumber, onClose, onConfirm, }) {
    if (pageNumber == null)
        return null;
    return (_jsxs(DialogShell, { open: open, onClose: onClose, children: [_jsx("h2", { className: "mb-1 font-serif text-[20px] font-semibold text-ink", children: "Delete page?" }), _jsxs("p", { className: "mb-5 font-serif italic text-[13px] text-ink-2 leading-relaxed", children: ["Page ", pageNumber, " will be permanently deleted from your library and the server. This cannot be undone."] }), _jsxs("div", { className: "flex justify-end gap-2", children: [_jsx(InkButton, { variant: "ghost", small: true, onClick: onClose, children: "cancel" }), _jsx(InkButton, { variant: "hanko", small: true, onClick: onConfirm, children: "delete" })] })] }));
}
export function EditChapterDialog({ open, chapter, onClose, onSubmit, onRequestDelete, }) {
    const [number, setNumber] = useState("1");
    const [title, setTitle] = useState("");
    useEffect(() => {
        if (!open || !chapter)
            return;
        setNumber(String(chapter.number));
        setTitle(chapter.title ?? "");
    }, [open, chapter]);
    if (!chapter)
        return null;
    const handleSubmit = () => {
        const num = parseFloat(number);
        if (isNaN(num))
            return;
        onSubmit({ number: num, title: title.trim() || undefined });
        onClose();
    };
    return (_jsxs(DialogShell, { open: open, onClose: onClose, children: [_jsx("h2", { className: "mb-1 font-serif text-[20px] font-semibold text-ink", children: "Edit chapter" }), _jsx("p", { className: "mb-5 font-serif italic text-[12px] text-ink-3", children: "Rename or renumber this chapter." }), _jsx("input", { className: inputClass, placeholder: "Chapter number", type: "number", step: "0.5", value: number, onChange: (e) => setNumber(e.target.value), autoFocus: true }), _jsx("input", { className: inputClass, placeholder: "Title (optional)", value: title, onChange: (e) => setTitle(e.target.value) }), _jsxs("div", { className: "flex justify-between items-center mt-4", children: [_jsx("button", { type: "button", onClick: onRequestDelete, className: "bg-transparent border-0 font-serif italic text-[12px] text-hanko-dk hover:text-hanko cursor-pointer", children: "Delete chapter\u2026" }), _jsxs("div", { className: "flex gap-2", children: [_jsx(InkButton, { variant: "ghost", small: true, onClick: onClose, children: "cancel" }), _jsx(InkButton, { variant: "primary", small: true, onClick: handleSubmit, children: "save" })] })] })] }));
}
export function DeleteChapterConfirmDialog({ open, chapter, pageCount, onClose, onConfirm, }) {
    if (!chapter)
        return null;
    const titleSuffix = chapter.title ? ` — ${chapter.title}` : "";
    return (_jsxs(DialogShell, { open: open, onClose: onClose, children: [_jsx("h2", { className: "mb-1 font-serif text-[20px] font-semibold text-ink", children: "Delete chapter?" }), _jsxs("p", { className: "mb-5 font-serif italic text-[13px] text-ink-2 leading-relaxed", children: ["Chapter ", chapter.number, titleSuffix, " and all ", pageCount, " page", pageCount === 1 ? "" : "s", " will be permanently deleted from your library and the server. This cannot be undone."] }), _jsxs("div", { className: "flex justify-end gap-2", children: [_jsx(InkButton, { variant: "ghost", small: true, onClick: onClose, children: "cancel" }), _jsx(InkButton, { variant: "hanko", small: true, onClick: onConfirm, children: "delete" })] })] }));
}
export function ResetPageConfirmDialog({ open, pageNumber, onClose, onConfirm, }) {
    return (_jsxs(DialogShell, { open: open, onClose: onClose, children: [_jsx("h2", { className: "mb-1 font-serif text-[20px] font-semibold text-ink", children: "Reset this page?" }), _jsxs("p", { className: "mb-5 font-serif italic text-[13px] text-ink-2 leading-relaxed", children: ["All detection, OCR, translation, inpaint, and render artifacts for", pageNumber != null ? ` page ${pageNumber}` : " this page", " will be cleared. The source image is preserved."] }), _jsxs("div", { className: "flex justify-end gap-2", children: [_jsx(InkButton, { variant: "ghost", small: true, onClick: onClose, children: "cancel" }), _jsx(InkButton, { variant: "hanko", small: true, onClick: onConfirm, children: "reset" })] })] }));
}
