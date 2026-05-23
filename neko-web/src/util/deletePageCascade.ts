import { libraryDb, type LibraryPage } from "../db/libraryDb";
import { api } from "../api/client";

export interface DeletePageCascadeOptions {
  skipChapterRewrite?: boolean;
}

function isNotFoundError(err: unknown): boolean {
  if (err && typeof err === "object" && "status" in err) {
    return (err as { status: number }).status === 404;
  }
  return false;
}

export async function deletePageCascade(
  page: LibraryPage,
  opts: DeletePageCascadeOptions = {},
): Promise<void> {
  let serverErr: unknown = null;
  try {
    await api.deletePage(page.serverPageId);
  } catch (err) {
    if (!isNotFoundError(err)) serverErr = err;
  }

  const db = await libraryDb();
  await db.delete("pages", page.id);
  try {
    await db.delete("pageFlags", page.serverPageId);
  } catch {
    /* pageFlags row may not exist — ignore */
  }

  if (!opts.skipChapterRewrite) {
    const chapter = await db.get("chapters", page.chapterId);
    if (chapter) {
      chapter.pageIds = chapter.pageIds.filter((id) => id !== page.serverPageId);
      chapter.updatedAt = new Date();
      await db.put("chapters", chapter);
    }

    const remaining = await db.getAllFromIndex("pages", "by-chapter", page.chapterId);
    remaining.sort((a, b) => a.sortOrder - b.sortOrder);
    for (let i = 0; i < remaining.length; i++) {
      if (remaining[i].sortOrder !== i) {
        remaining[i].sortOrder = i;
        await db.put("pages", remaining[i]);
      }
    }
  }

  if (serverErr) throw serverErr;
}
