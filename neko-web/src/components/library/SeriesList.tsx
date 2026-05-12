import { useEffect, useState } from "react";
import { libraryDb, type Series } from "../../db/libraryDb";

interface Props {
  selectedId: string | null;
  onSelect: (id: string) => void;
  onAdd: () => void;
  onDelete: (id: string) => void;
  refreshKey: number;
}

export default function SeriesList({ selectedId, onSelect, onAdd, onDelete, refreshKey }: Props) {
  const [series, setSeries] = useState<Series[]>([]);

  useEffect(() => {
    (async () => {
      const db = await libraryDb();
      setSeries(await db.getAll("series"));
    })();
  }, [refreshKey]);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-neutral-700 p-3">
        <span className="text-xs font-semibold uppercase text-neutral-400">Series</span>
        <button onClick={onAdd} className="text-lg leading-none text-neutral-400 hover:text-white">+</button>
      </div>
      <div className="flex-1 overflow-y-auto">
        {series.map((s) => (
          <div
            key={s.id}
            className={`flex cursor-pointer items-center justify-between px-3 py-2 text-sm ${
              selectedId === s.id ? "bg-neutral-700" : "hover:bg-neutral-800"
            }`}
            onClick={() => onSelect(s.id)}
            onContextMenu={(e) => {
              e.preventDefault();
              if (confirm(`Delete "${s.name}"?`)) onDelete(s.id);
            }}
          >
            <span className="truncate">{s.name}</span>
            {s.author && <span className="ml-2 shrink-0 text-xs text-neutral-500">{s.author}</span>}
          </div>
        ))}
      </div>
    </div>
  );
}
