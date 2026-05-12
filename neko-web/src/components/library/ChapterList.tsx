import { useEffect, useState } from "react";
import { libraryDb, type Chapter } from "../../db/libraryDb";

interface Props {
  seriesId: string;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onAdd: () => void;
  onDelete: (id: string) => void;
  refreshKey: number;
}

export default function ChapterList({ seriesId, selectedId, onSelect, onAdd, onDelete, refreshKey }: Props) {
  const [chapters, setChapters] = useState<Chapter[]>([]);

  useEffect(() => {
    (async () => {
      const db = await libraryDb();
      const all = await db.getAllFromIndex("chapters", "by-series", seriesId);
      setChapters(all.sort((a, b) => a.number - b.number));
    })();
  }, [seriesId, refreshKey]);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-neutral-700 p-3">
        <span className="text-xs font-semibold uppercase text-neutral-400">Chapters</span>
        <button onClick={onAdd} className="text-lg leading-none text-neutral-400 hover:text-white">+</button>
      </div>
      <div className="flex-1 overflow-y-auto">
        {chapters.map((ch) => (
          <div
            key={ch.id}
            className={`flex cursor-pointer items-center justify-between px-3 py-2 text-sm ${
              selectedId === ch.id ? "bg-neutral-700" : "hover:bg-neutral-800"
            }`}
            onClick={() => onSelect(ch.id)}
            onContextMenu={(e) => {
              e.preventDefault();
              if (confirm(`Delete Chapter ${ch.number}?`)) onDelete(ch.id);
            }}
          >
            <span>Ch. {ch.number}</span>
            {ch.title && <span className="ml-2 truncate text-xs text-neutral-500">{ch.title}</span>}
            <span className="ml-auto shrink-0 text-xs text-neutral-500">{ch.pageIds.length}p</span>
          </div>
        ))}
      </div>
    </div>
  );
}
