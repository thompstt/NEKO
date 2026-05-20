/**
 * PageThumb — small preview of a page.
 *
 * Fetches the compressed 400px JPEG from /pages/{id}/thumbnail, caches the
 * blob in libraryDb.pages.thumbnailBlob, and renders an <img>. The thumbnail
 * always represents the *original* upload — translation progress is
 * conveyed by ProgressDots underneath the tile.
 */

import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { libraryDb } from "../../db/libraryDb";

interface Props {
  pageId: string;          // serverPageId
  alt?: string;
  className?: string;
}

async function readCached(pageId: string): Promise<Blob | null> {
  const db = await libraryDb();
  const rows = await db.getAllFromIndex("pages", "by-pageId", pageId);
  return rows[0]?.thumbnailBlob ?? null;
}

async function writeCached(pageId: string, blob: Blob): Promise<void> {
  const db = await libraryDb();
  const rows = await db.getAllFromIndex("pages", "by-pageId", pageId);
  const row = rows[0];
  if (!row) return; // not in library — skip caching, harmless
  await db.put("pages", { ...row, thumbnailBlob: blob });
}

export default function PageThumb({ pageId, alt = "page", className }: Props) {
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    let revoked = false;
    let objectUrl: string | null = null;

    (async () => {
      const cached = await readCached(pageId);
      if (cached) {
        objectUrl = URL.createObjectURL(cached);
        if (!revoked) setUrl(objectUrl);
        return;
      }
      try {
        const blob = await api.getThumbnail(pageId);
        if (revoked) return;
        await writeCached(pageId, blob);
        objectUrl = URL.createObjectURL(blob);
        if (!revoked) setUrl(objectUrl);
      } catch {
        // ignore — placeholder stays visible
      }
    })();

    return () => {
      revoked = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [pageId]);

  if (!url) {
    return (
      <div
        className={`w-full h-full bg-paper-dk flex items-center justify-center font-serif italic text-ink-3 text-[10px] ${className ?? ""}`}
      >
        loading…
      </div>
    );
  }
  return <img src={url} alt={alt} className={`w-full h-full object-contain ${className ?? ""}`} />;
}
