import { useState, useCallback } from "react";
import SeriesList from "../components/library/SeriesList";
import ChapterList from "../components/library/ChapterList";
import PageGrid from "../components/library/PageGrid";
import { CreateSeriesDialog, CreateChapterDialog } from "../components/library/LibraryDialogs";
import { libraryDb, type Series, type Chapter } from "../db/libraryDb";

export default function LibraryView() {
  const [selectedSeries, setSelectedSeries] = useState<string | null>(null);
  const [selectedChapter, setSelectedChapter] = useState<string | null>(null);
  const [showNewSeries, setShowNewSeries] = useState(false);
  const [showNewChapter, setShowNewChapter] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  const refresh = useCallback(() => setRefreshKey((k) => k + 1), []);

  const handleCreateSeries = async (name: string, author?: string) => {
    const db = await libraryDb();
    const series: Series = {
      id: crypto.randomUUID(),
      name,
      author,
      sourceLanguage: "ja",
      targetLanguage: "en",
      createdAt: new Date(),
      updatedAt: new Date(),
    };
    await db.put("series", series);
    setSelectedSeries(series.id);
    refresh();
  };

  const handleDeleteSeries = async (id: string) => {
    const db = await libraryDb();
    const chapters = await db.getAllFromIndex("chapters", "by-series", id);
    const tx = db.transaction(["series", "chapters", "pages"], "readwrite");
    for (const ch of chapters) {
      const pages = await db.getAllFromIndex("pages", "by-chapter", ch.id);
      for (const p of pages) await tx.objectStore("pages").delete(p.id);
      await tx.objectStore("chapters").delete(ch.id);
    }
    await tx.objectStore("series").delete(id);
    await tx.done;
    if (selectedSeries === id) { setSelectedSeries(null); setSelectedChapter(null); }
    refresh();
  };

  const handleCreateChapter = async (number: number, title?: string) => {
    if (!selectedSeries) return;
    const db = await libraryDb();
    const chapter: Chapter = {
      id: crypto.randomUUID(),
      seriesId: selectedSeries,
      number,
      title,
      pageIds: [],
      createdAt: new Date(),
      updatedAt: new Date(),
    };
    await db.put("chapters", chapter);
    setSelectedChapter(chapter.id);
    refresh();
  };

  const handleDeleteChapter = async (id: string) => {
    const db = await libraryDb();
    const tx = db.transaction(["chapters", "pages"], "readwrite");
    const pages = await db.getAllFromIndex("pages", "by-chapter", id);
    for (const p of pages) await tx.objectStore("pages").delete(p.id);
    await tx.objectStore("chapters").delete(id);
    await tx.done;
    if (selectedChapter === id) setSelectedChapter(null);
    refresh();
  };

  return (
    <div className="flex h-full">
      <div className="w-52 shrink-0 border-r border-neutral-700">
        <SeriesList
          selectedId={selectedSeries}
          onSelect={(id) => { setSelectedSeries(id); setSelectedChapter(null); }}
          onAdd={() => setShowNewSeries(true)}
          onDelete={handleDeleteSeries}
          refreshKey={refreshKey}
        />
      </div>
      {selectedSeries && (
        <div className="w-48 shrink-0 border-r border-neutral-700">
          <ChapterList
            seriesId={selectedSeries}
            selectedId={selectedChapter}
            onSelect={setSelectedChapter}
            onAdd={() => setShowNewChapter(true)}
            onDelete={handleDeleteChapter}
            refreshKey={refreshKey}
          />
        </div>
      )}
      <div className="flex-1">
        {selectedChapter ? (
          <PageGrid chapterId={selectedChapter} seriesId={selectedSeries!} refreshKey={refreshKey} onRefresh={refresh} />
        ) : (
          <div className="flex h-full items-center justify-center text-sm text-neutral-500">
            {selectedSeries ? "Select a chapter" : "Select or create a series"}
          </div>
        )}
      </div>

      <CreateSeriesDialog open={showNewSeries} onClose={() => setShowNewSeries(false)} onSubmit={handleCreateSeries} />
      <CreateChapterDialog open={showNewChapter} onClose={() => setShowNewChapter(false)} onSubmit={handleCreateChapter} />
    </div>
  );
}
