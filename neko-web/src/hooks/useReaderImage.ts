import { useEffect, useState } from "react";
import { api } from "../api/client";
import { libraryDb } from "../db/libraryDb";
import type { ReaderPageInfo, ReaderViewMode } from "../stores/readerStore";

interface Args {
  page: ReaderPageInfo;
  view: ReaderViewMode;
  active: boolean;
}

interface Result {
  url: string | null;
  /** True when the translated view is showing the original (render not ready). */
  untranslated: boolean;
}

async function originalBlob(pageId: string): Promise<Blob | null> {
  const db = await libraryDb();
  const rows = await db.getAllFromIndex("pages", "by-pageId", pageId);
  return rows[0]?.originalBlob ?? null;
}

/**
 * Resolve a chapter page to a displayable object URL.
 *  - original view: the raw upload from IndexedDB.
 *  - translated view + renderDone: the server `render` artifact, falling back to
 *    the original (untranslated=true) if the fetch fails.
 *  - translated view + !renderDone: the original, untranslated=true (no fetch).
 * Loads only when `active`; revokes its object URL on change/unmount.
 */
export function useReaderImage({ page, view, active }: Args): Result {
  const [url, setUrl] = useState<string | null>(null);
  const [untranslated, setUntranslated] = useState(false);

  useEffect(() => {
    if (!active) {
      setUrl(null);
      return;
    }
    let cancelled = false;
    let objectUrl: string | null = null;

    const show = (blob: Blob, isUntranslated: boolean) => {
      if (cancelled) return;
      objectUrl = URL.createObjectURL(blob);
      setUrl(objectUrl);
      setUntranslated(isUntranslated);
    };

    (async () => {
      if (view === "original") {
        const blob = await originalBlob(page.pageId);
        if (blob) show(blob, false);
        return;
      }
      // translated
      if (page.renderDone) {
        try {
          const blob = await api.getArtifactBlob(page.pageId, "render");
          show(blob, false);
          return;
        } catch {
          // fall through to original
        }
      }
      const orig = await originalBlob(page.pageId);
      if (orig) show(orig, true);
    })();

    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [page.pageId, page.renderDone, view, active]);

  return { url, untranslated };
}
