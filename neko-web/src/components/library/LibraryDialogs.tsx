import { useState } from "react";

interface DialogProps {
  open: boolean;
  onClose: () => void;
}

function DialogShell({ open, onClose, children }: DialogProps & { children: React.ReactNode }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div className="w-96 rounded-lg bg-neutral-800 p-6 shadow-xl" onClick={(e) => e.stopPropagation()}>
        {children}
      </div>
    </div>
  );
}

export function CreateSeriesDialog({
  open, onClose, onSubmit,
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
      <h2 className="mb-4 text-lg font-semibold">New Series</h2>
      <input className="mb-3 w-full rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        placeholder="Series name" value={name} onChange={(e) => setName(e.target.value)} autoFocus
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()} />
      <input className="mb-4 w-full rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        placeholder="Author (optional)" value={author} onChange={(e) => setAuthor(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()} />
      <div className="flex justify-end gap-2">
        <button onClick={onClose} className="rounded px-3 py-1.5 text-sm text-neutral-400 hover:text-white">Cancel</button>
        <button onClick={handleSubmit} className="rounded bg-blue-600 px-3 py-1.5 text-sm hover:bg-blue-700">Create</button>
      </div>
    </DialogShell>
  );
}

export function CreateChapterDialog({
  open, onClose, onSubmit,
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
      <h2 className="mb-4 text-lg font-semibold">New Chapter</h2>
      <input className="mb-3 w-full rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        placeholder="Chapter number" type="number" step="0.5" value={number}
        onChange={(e) => setNumber(e.target.value)} autoFocus
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()} />
      <input className="mb-4 w-full rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        placeholder="Title (optional)" value={title} onChange={(e) => setTitle(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()} />
      <div className="flex justify-end gap-2">
        <button onClick={onClose} className="rounded px-3 py-1.5 text-sm text-neutral-400 hover:text-white">Cancel</button>
        <button onClick={handleSubmit} className="rounded bg-blue-600 px-3 py-1.5 text-sm hover:bg-blue-700">Create</button>
      </div>
    </DialogShell>
  );
}
