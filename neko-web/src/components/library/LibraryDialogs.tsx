import { useState } from "react";
import InkButton from "../shared/InkButton";

interface DialogProps {
  open: boolean;
  onClose: () => void;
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

export function CreateChapterDialog({
  open,
  onClose,
  onSubmit,
}: DialogProps & { onSubmit: (number: number, title?: string) => void }) {
  const [number, setNumber] = useState("1");
  const [title, setTitle] = useState("");

  const handleSubmit = () => {
    const num = parseFloat(number);
    if (isNaN(num)) return;
    onSubmit(num, title.trim() || undefined);
    setNumber("1");
    setTitle("");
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
        onChange={(e) => setTitle(e.target.value)}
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
