import { useReaderImage } from "../../hooks/useReaderImage";
import type { ReaderPageInfo, ReaderViewMode } from "../../stores/readerStore";

/** Fallback aspect (height / width) for placeholder boxes before an image loads. */
const DEFAULT_ASPECT = 1.4;

interface Props {
  page: ReaderPageInfo;
  view: ReaderViewMode;
  active: boolean;
  /** CSS px width to render the page at (zoom applied by the parent). */
  displayWidth: number;
  /** Reports the image's natural size once loaded (for fit computation). */
  onNaturalSize?: (size: { width: number; height: number }) => void;
}

export default function ReaderPage({ page, view, active, displayWidth, onNaturalSize }: Props) {
  const { url, untranslated } = useReaderImage({ page, view, active });

  if (!url) {
    return (
      <div
        data-testid="reader-page-placeholder"
        className="relative bg-ink-2/10 animate-pulse mx-auto"
        style={{ width: displayWidth, height: displayWidth * DEFAULT_ASPECT }}
      />
    );
  }

  return (
    <div className="relative mx-auto" style={{ width: displayWidth }}>
      <img
        src={url}
        alt={`page ${page.sortOrder + 1}`}
        className="block w-full h-auto select-none"
        draggable={false}
        onLoad={(e) => {
          const img = e.currentTarget;
          onNaturalSize?.({ width: img.naturalWidth, height: img.naturalHeight });
        }}
      />
      {untranslated && (
        <span className="absolute top-2 right-2 px-2 py-0.5 rounded-sm bg-ink/70 text-paper font-serif italic text-[11px] pointer-events-none">
          untranslated
        </span>
      )}
    </div>
  );
}
