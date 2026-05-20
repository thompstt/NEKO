/**
 * PageThumb — preview of a page as a small image.
 *
 * Prefers the **rendered** artifact (the final composited page) when available;
 * falls back to the inpainted artifact, then to the original upload.
 *
 * NOTE for Claude Code: this assumes the server exposes:
 *   GET /pages/{id}/image                    (raw upload)
 *   GET /pages/{id}/artifacts/{stage}        (already in api/client.ts via getArtifactBlob)
 *
 * Adjust the URL fn below if the route differs.
 */

import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { PipelineStage } from "../../api/types";

interface Props {
  pageId: string;
  completedStages: PipelineStage[];
  alt?: string;
  className?: string;
}

export default function PageThumb({ pageId, completedStages, alt = "page", className }: Props) {
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    // Pick the best available preview.
    let stage: "render" | "inpaint" | null = null;
    if (completedStages.includes("render")) stage = "render";
    else if (completedStages.includes("inpaint")) stage = "inpaint";

    let revoked = false;
    let blobUrl: string | null = null;

    (async () => {
      try {
        const blob = stage
          ? await api.getArtifactBlob(pageId, stage)
          : await api.getOriginalImage(pageId); // assumed; see comment above
        if (revoked) return;
        blobUrl = URL.createObjectURL(blob);
        setUrl(blobUrl);
      } catch {
        // ignore — fall through to placeholder
      }
    })();

    return () => {
      revoked = true;
      if (blobUrl) URL.revokeObjectURL(blobUrl);
    };
  }, [pageId, completedStages.join(",")]);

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
