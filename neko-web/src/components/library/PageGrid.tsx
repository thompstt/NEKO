import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../../api/client";
import { libraryDb, type LibraryPage } from "../../db/libraryDb";
import { useToastStore } from "../../stores/toastStore";

interface Props {
  chapterId: string;
  seriesId: string;
  refreshKey: number;
  onRefresh: () => void;
}

function makeThumbnail(file: File): Promise<Blob> {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement("canvas");
      const scale = 200 / img.width;
      canvas.width = 200;
      canvas.height = img.height * scale;
      canvas.getContext("2d")!.drawImage(img, 0, 0, canvas.width, canvas.height);
      canvas.toBlob((b) => resolve(b!), "image/jpeg", 0.7);
    };
    img.src = URL.createObjectURL(file);
  });
}

export default function PageGrid({ chapterId, seriesId: _seriesId, refreshKey, onRefresh }: Props) {
  const [pages, setPages] = useState<LibraryPage[]>([]);
  const [thumbUrls, setThumbUrls] = useState<Record<string, string>>({});
  const navigate = useNavigate();
  const toast = useToastStore((s) => s.show);

  const refresh = useCallback(async () => {
    const db = await libraryDb();
    const all = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    setPages(all.sort((a, b) => a.sortOrder - b.sortOrder));
    const urls: Record<string, string> = {};
    for (const p of all) {
      if (p.thumbnailBlob) urls[p.id] = URL.createObjectURL(p.thumbnailBlob);
    }
    setThumbUrls(urls);
  }, [chapterId]);

  useEffect(() => { refresh(); }, [refresh, refreshKey]);

  const handleDrop = useCallback(async (e: React.DragEvent) => {
    e.preventDefault();
    const files = Array.from(e.dataTransfer.files).filter((f) => f.type.startsWith("image/"));
    if (files.length === 0) return;

    const db = await libraryDb();
    const chapter = await db.get("chapters", chapterId);
    if (!chapter) return;

    for (let i = 0; i < files.length; i++) {
      try {
        const result = await api.uploadPage(files[i]);
        const thumb = await makeThumbnail(files[i]);
        const pageRecord: LibraryPage = {
          id: crypto.randomUUID(),
          chapterId,
          serverPageId: result.pageId,
          originalBlob: files[i],
          thumbnailBlob: thumb,
          sortOrder: chapter.pageIds.length + i,
        };
        await db.put("pages", pageRecord);
        chapter.pageIds.push(result.pageId);
      } catch (err) {
        toast((err as Error).message, "error");
      }
    }
    chapter.updatedAt = new Date();
    await db.put("chapters", chapter);
    refresh();
    onRefresh();
  }, [chapterId, toast, refresh, onRefresh]);

  const handleFileInput = useCallback(async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files) return;
    const dt = new DataTransfer();
    for (const f of files) dt.items.add(f);
    const fakeEvent = { preventDefault: () => {}, dataTransfer: dt } as unknown as React.DragEvent;
    await handleDrop(fakeEvent);
    e.target.value = "";
  }, [handleDrop]);

  return (
    <div className="h-full overflow-y-auto p-4" onDragOver={(e) => e.preventDefault()} onDrop={handleDrop}>
      <div className="mb-3 flex items-center gap-2">
        <label className="cursor-pointer rounded bg-blue-600 px-3 py-1.5 text-sm hover:bg-blue-700">
          Upload Pages
          <input type="file" accept="image/*" multiple className="hidden" onChange={handleFileInput} />
        </label>
      </div>
      {pages.length === 0 ? (
        <p className="mt-12 text-center text-sm text-neutral-500">Drop images here or click Upload</p>
      ) : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(140px,1fr))] gap-3">
          {pages.map((p) => (
            <div key={p.id} className="cursor-pointer overflow-hidden rounded bg-neutral-800 hover:ring-2 hover:ring-blue-500"
              onClick={() => navigate(`/workspace/${p.serverPageId}`)}>
              {thumbUrls[p.id] ? (
                <img src={thumbUrls[p.id]} className="aspect-[3/4] w-full object-cover" alt={`Page ${p.sortOrder + 1}`} />
              ) : (
                <div className="flex aspect-[3/4] items-center justify-center text-xs text-neutral-500">No preview</div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
