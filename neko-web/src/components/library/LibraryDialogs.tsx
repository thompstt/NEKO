import { useEffect, useRef, useState } from "react";
import InkButton from "../shared/InkButton";
import type { SeriesRecord as Series } from "../../api/types";
import { api } from "../../api/client";

interface DialogProps {
  open: boolean;
  onClose: () => void;
}

export interface SeriesEditPatch {
  name: string;
  author?: string;
  notes?: string;
  sourceLanguage: string;
  targetLanguage: string;
}

function DialogShell({ open, onClose, children }: DialogProps & { children: React.ReactNode }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-ink/45" onClick={onClose}>
      <div
        className="w-[420px] bg-page rounded-[3px] p-7 shadow-modal border border-ink-3/15"
        onClick={(e) => e.stopPropagation()}
      >
        {children}
      </div>
    </div>
  );
}

const inputClass =
  "mb-3 w-full bg-page border border-ink-3/40 rounded-[2px] px-3 py-2 font-serif text-[14px] text-ink outline-none focus:border-hanko";

export function CreateSeriesDialog({
  open,
  onClose,
  onSubmit,
}: DialogProps & { onSubmit: (name: string, author?: string) => void }) {
  const [name, setName] = useState("");
  const [author, setAuthor] = useState("");

  const handleSubmit = () => {
    if (!name.trim()) return;
    onSubmit(name.trim(), author.trim() || undefined);
    setName("");
    setAuthor("");
    onClose();
  };

  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">New series</h2>
      <p className="mb-5 font-serif italic text-[12px] text-ink-3">A new shelf on the desk.</p>
      <input
        className={inputClass}
        placeholder="Series name"
        value={name}
        onChange={(e) => setName(e.target.value)}
        autoFocus
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
      />
      <input
        className={inputClass}
        placeholder="Author (optional)"
        value={author}
        onChange={(e) => setAuthor(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
      />
      <div className="flex justify-end gap-2 mt-4">
        <InkButton variant="ghost" small onClick={onClose}>
          cancel
        </InkButton>
        <InkButton variant="primary" small onClick={handleSubmit}>
          create
        </InkButton>
      </div>
    </DialogShell>
  );
}

export function EditSeriesDialog({
  open,
  series,
  onClose,
  onSubmit,
  onRequestDelete,
}: DialogProps & {
  series: Series | null;
  onSubmit: (patch: SeriesEditPatch) => void;
  onRequestDelete: () => void;
}) {
  const [name, setName] = useState("");
  const [author, setAuthor] = useState("");
  const [notes, setNotes] = useState("");
  const [sourceLanguage, setSourceLanguage] = useState("ja");
  const [targetLanguage, setTargetLanguage] = useState("en");

  // Reseed local state when the target series changes or the dialog reopens.
  useEffect(() => {
    if (!open || !series) return;
    setName(series.name);
    setAuthor(series.author ?? "");
    setNotes(series.notes ?? "");
    setSourceLanguage(series.sourceLanguage);
    setTargetLanguage(series.targetLanguage);
  }, [open, series]);

  if (!series) return null;

  const handleSubmit = () => {
    if (!name.trim()) return;
    onSubmit({
      name: name.trim(),
      author: author.trim() || undefined,
      notes: notes.trim() || undefined,
      sourceLanguage: sourceLanguage.trim() || "ja",
      targetLanguage: targetLanguage.trim() || "en",
    });
    onClose();
  };

  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">Edit series</h2>
      <p className="mb-5 font-serif italic text-[12px] text-ink-3">Update title, author, and translation languages.</p>
      <input
        className={inputClass}
        placeholder="Series name"
        value={name}
        onChange={(e) => setName(e.target.value)}
        autoFocus
      />
      <input
        className={inputClass}
        placeholder="Author (optional)"
        value={author}
        onChange={(e) => setAuthor(e.target.value)}
      />
      <textarea
        className={`${inputClass} resize-none font-serif`}
        rows={3}
        placeholder="Notes (optional)"
        value={notes}
        onChange={(e) => setNotes(e.target.value)}
      />
      <div className="grid grid-cols-2 gap-2">
        <input
          className={inputClass}
          placeholder="Source language (e.g. ja)"
          value={sourceLanguage}
          onChange={(e) => setSourceLanguage(e.target.value)}
        />
        <input
          className={inputClass}
          placeholder="Target language (e.g. en)"
          value={targetLanguage}
          onChange={(e) => setTargetLanguage(e.target.value)}
        />
      </div>
      <div className="flex justify-between items-center mt-4">
        <button
          type="button"
          onClick={onRequestDelete}
          className="bg-transparent border-0 font-serif italic text-[12px] text-hanko-dk hover:text-hanko cursor-pointer"
        >
          Delete series…
        </button>
        <div className="flex gap-2">
          <InkButton variant="ghost" small onClick={onClose}>
            cancel
          </InkButton>
          <InkButton variant="primary" small onClick={handleSubmit}>
            save
          </InkButton>
        </div>
      </div>
    </DialogShell>
  );
}

export function DeleteSeriesConfirmDialog({
  open,
  series,
  onClose,
  onConfirm,
}: DialogProps & {
  series: Series | null;
  onConfirm: () => void;
}) {
  if (!series) return null;
  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">Delete series?</h2>
      <p className="mb-5 font-serif italic text-[13px] text-ink-2 leading-relaxed">
        “{series.name}” and all of its chapters and pages will be permanently
        deleted from your library and the server. This cannot be undone.
      </p>
      <div className="flex justify-end gap-2">
        <InkButton variant="ghost" small onClick={onClose}>
          cancel
        </InkButton>
        <InkButton variant="hanko" small onClick={onConfirm}>
          delete
        </InkButton>
      </div>
    </DialogShell>
  );
}

export interface GallerySubmitInfo {
  galleryId: number;
  pageCount: number;
}

export function CreateChapterDialog({
  open,
  onClose,
  onSubmit,
}: DialogProps & {
  onSubmit: (number: number, title?: string, gallery?: GallerySubmitInfo) => void;
}) {
  const [number, setNumber] = useState("1");
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [resolving, setResolving] = useState(false);
  const [gallery, setGallery] = useState<{ galleryId: number; title: string; pageCount: number } | null>(null);
  const [urlError, setUrlError] = useState<string | null>(null);
  // Track whether the user typed their own title so we don't clobber it.
  const titleTouched = useRef(false);
  // Sequence counter to discard stale in-flight resolves.
  const resolveSeq = useRef(0);

  // Reset everything when the dialog opens fresh.
  useEffect(() => {
    if (open) {
      setNumber("1"); setTitle(""); setUrl("");
      setGallery(null); setUrlError(null); setResolving(false);
      titleTouched.current = false;
    }
  }, [open]);

  // Debounced resolve when the URL changes.
  useEffect(() => {
    const trimmed = url.trim();
    if (!trimmed) { setGallery(null); setUrlError(null); setResolving(false); return; }
    setResolving(true);
    setUrlError(null);
    const handle = setTimeout(async () => {
      const seq = ++resolveSeq.current;
      try {
        const info = await api.resolveGallery(trimmed);
        if (seq !== resolveSeq.current) return;
        setGallery({ galleryId: info.galleryId, title: info.title, pageCount: info.pageCount });
        setUrlError(null);
        if (!titleTouched.current && info.title) setTitle(info.title);
      } catch (err) {
        if (seq !== resolveSeq.current) return;
        setGallery(null);
        const status = (err as { status?: number }).status;
        setUrlError(status === 400 ? "Couldn't read that link" : "hitomi.la unreachable");
      } finally {
        if (seq === resolveSeq.current) setResolving(false);
      }
    }, 500);
    return () => clearTimeout(handle);
  }, [url]);

  const handleSubmit = () => {
    const num = parseFloat(number);
    if (isNaN(num)) return;
    onSubmit(
      num,
      title.trim() || undefined,
      gallery ? { galleryId: gallery.galleryId, pageCount: gallery.pageCount } : undefined,
    );
    onClose();
  };

  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">New chapter</h2>
      <p className="mb-5 font-serif italic text-[12px] text-ink-3">A new folder of pages to translate.</p>
      <input
        className={inputClass}
        placeholder="Chapter number"
        type="number"
        step="0.5"
        value={number}
        onChange={(e) => setNumber(e.target.value)}
        autoFocus
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
      />
      <input
        className={inputClass}
        placeholder="Title (optional)"
        value={title}
        onChange={(e) => { titleTouched.current = true; setTitle(e.target.value); }}
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
      />
      <input
        className={inputClass}
        placeholder="Source URL (optional — hitomi.la gallery)"
        value={url}
        onChange={(e) => setUrl(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
      />
      {resolving && (
        <p className="mb-3 -mt-1 font-serif italic text-[12px] text-ink-3">Reading link…</p>
      )}
      {gallery && !resolving && (
        <p className="mb-3 -mt-1 font-serif italic text-[12px] text-ink-2">
          "{gallery.title}" · {gallery.pageCount} pages
        </p>
      )}
      {urlError && !resolving && (
        <p className="mb-3 -mt-1 font-serif italic text-[12px] text-hanko-dk">{urlError}</p>
      )}
      <div className="flex justify-end gap-2 mt-4">
        <InkButton variant="ghost" small onClick={onClose}>
          cancel
        </InkButton>
        <InkButton variant="primary" small onClick={handleSubmit}>
          create
        </InkButton>
      </div>
    </DialogShell>
  );
}

export function DeletePageConfirmDialog({
  open,
  pageNumber,
  onClose,
  onConfirm,
}: DialogProps & {
  pageNumber: number | null;
  onConfirm: () => void;
}) {
  if (pageNumber == null) return null;
  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">Delete page?</h2>
      <p className="mb-5 font-serif italic text-[13px] text-ink-2 leading-relaxed">
        Page {pageNumber} will be permanently deleted from your library and the
        server. This cannot be undone.
      </p>
      <div className="flex justify-end gap-2">
        <InkButton variant="ghost" small onClick={onClose}>
          cancel
        </InkButton>
        <InkButton variant="hanko" small onClick={onConfirm}>
          delete
        </InkButton>
      </div>
    </DialogShell>
  );
}

export interface ChapterEditPatch {
  number: number;
  title?: string;
}

export function EditChapterDialog({
  open,
  chapter,
  onClose,
  onSubmit,
  onRequestDelete,
}: DialogProps & {
  chapter: { id: string; number: number; title?: string } | null;
  onSubmit: (patch: ChapterEditPatch) => void;
  onRequestDelete: () => void;
}) {
  const [number, setNumber] = useState("1");
  const [title, setTitle] = useState("");

  useEffect(() => {
    if (!open || !chapter) return;
    setNumber(String(chapter.number));
    setTitle(chapter.title ?? "");
  }, [open, chapter]);

  if (!chapter) return null;

  const handleSubmit = () => {
    const num = parseFloat(number);
    if (isNaN(num)) return;
    onSubmit({ number: num, title: title.trim() || undefined });
    onClose();
  };

  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">Edit chapter</h2>
      <p className="mb-5 font-serif italic text-[12px] text-ink-3">Rename or renumber this chapter.</p>
      <input
        className={inputClass}
        placeholder="Chapter number"
        type="number"
        step="0.5"
        value={number}
        onChange={(e) => setNumber(e.target.value)}
        autoFocus
      />
      <input
        className={inputClass}
        placeholder="Title (optional)"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
      />
      <div className="flex justify-between items-center mt-4">
        <button
          type="button"
          onClick={onRequestDelete}
          className="bg-transparent border-0 font-serif italic text-[12px] text-hanko-dk hover:text-hanko cursor-pointer"
        >
          Delete chapter…
        </button>
        <div className="flex gap-2">
          <InkButton variant="ghost" small onClick={onClose}>
            cancel
          </InkButton>
          <InkButton variant="primary" small onClick={handleSubmit}>
            save
          </InkButton>
        </div>
      </div>
    </DialogShell>
  );
}

export function DeleteChapterConfirmDialog({
  open,
  chapter,
  pageCount,
  onClose,
  onConfirm,
}: DialogProps & {
  chapter: { number: number; title?: string } | null;
  pageCount: number;
  onConfirm: () => void;
}) {
  if (!chapter) return null;
  const titleSuffix = chapter.title ? ` — ${chapter.title}` : "";
  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">Delete chapter?</h2>
      <p className="mb-5 font-serif italic text-[13px] text-ink-2 leading-relaxed">
        Chapter {chapter.number}{titleSuffix} and all {pageCount} page{pageCount === 1 ? "" : "s"} will be
        permanently deleted from your library and the server. This cannot be undone.
      </p>
      <div className="flex justify-end gap-2">
        <InkButton variant="ghost" small onClick={onClose}>
          cancel
        </InkButton>
        <InkButton variant="hanko" small onClick={onConfirm}>
          delete
        </InkButton>
      </div>
    </DialogShell>
  );
}

export function ResetPageConfirmDialog({
  open,
  pageNumber,
  onClose,
  onConfirm,
}: DialogProps & {
  pageNumber: number | null;
  onConfirm: () => void;
}) {
  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">Reset this page?</h2>
      <p className="mb-5 font-serif italic text-[13px] text-ink-2 leading-relaxed">
        All detection, OCR, translation, inpaint, and render artifacts for
        {pageNumber != null ? ` page ${pageNumber}` : " this page"} will be
        cleared. The source image is preserved.
      </p>
      <div className="flex justify-end gap-2">
        <InkButton variant="ghost" small onClick={onClose}>
          cancel
        </InkButton>
        <InkButton variant="hanko" small onClick={onConfirm}>
          reset
        </InkButton>
      </div>
    </DialogShell>
  );
}
