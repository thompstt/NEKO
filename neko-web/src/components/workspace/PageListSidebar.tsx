import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { libraryDb, type LibraryPage } from "../../db/libraryDb";

interface Props {
  currentPageId: string;
  chapterId: string | null;
}

export default function PageListSidebar({ currentPageId, chapterId }: Props) {
  const [pages, setPages] = useState<LibraryPage[]>([]);
  const [thumbUrls, setThumbUrls] = useState<Record<string, string>>({});
  const navigate = useNavigate();

  useEffect(() => {
    if (!chapterId) return;
    (async () => {
      const db = await libraryDb();
      const all = await db.getAllFromIndex("pages", "by-chapter", chapterId);
      setPages(all.sort((a, b) => a.sortOrder - b.sortOrder));
      const urls: Record<string, string> = {};
      for (const p of all) {
        if (p.thumbnailBlob) urls[p.id] = URL.createObjectURL(p.thumbnailBlob);
      }
      setThumbUrls(urls);
    })();
  }, [chapterId]);

  if (!chapterId) return null;

  return (
    <div className="flex h-full w-32 shrink-0 flex-col border-r border-neutral-700 overflow-y-auto">
      {pages.map((p) => (
        <div
          key={p.id}
          className={`cursor-pointer border-b border-neutral-800 p-1 ${
            p.serverPageId === currentPageId ? "bg-neutral-700" : "hover:bg-neutral-800"
          }`}
          onClick={() => navigate(`/workspace/${p.serverPageId}`)}
        >
          {thumbUrls[p.id] ? (
            <img src={thumbUrls[p.id]} className="aspect-[3/4] w-full object-cover rounded" />
          ) : (
            <div className="flex aspect-[3/4] items-center justify-center text-xs text-neutral-600">
              {p.sortOrder + 1}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
