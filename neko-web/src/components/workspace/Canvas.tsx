import { useCallback, useEffect, useRef, useState } from "react";
import { Stage, Layer, Image as KImage, Rect } from "react-konva";
import type Konva from "konva";
import { useWorkspaceStore } from "../../stores/workspaceStore";
import { usePipelineStore } from "../../stores/pipelineStore";
import { api } from "../../api/client";
import { libraryDb } from "../../db/libraryDb";
import type { TextRegion, DetectionResponse } from "../../api/types";
import RegionOverlay from "./RegionOverlay";

interface Props {
  pageId: string;
  onRegionSelect: (index: number | null, regions: TextRegion[]) => void;
  onRegionsChange: (regions: TextRegion[]) => void;
}

export default function Canvas({ pageId, onRegionSelect, onRegionsChange }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<Konva.Stage>(null);
  const [containerSize, setContainerSize] = useState({ width: 800, height: 600 });
  const [image, setImage] = useState<HTMLImageElement | null>(null);
  const [maskImage, setMaskImage] = useState<HTMLImageElement | null>(null);
  const [renderImage, setRenderImage] = useState<HTMLImageElement | null>(null);
  const [regions, setRegions] = useState<TextRegion[]>([]);
  const [drawStart, setDrawStart] = useState<{ x: number; y: number } | null>(null);
  const [drawRect, setDrawRect] = useState<{ x: number; y: number; w: number; h: number } | null>(null);

  const scale = useWorkspaceStore((s) => s.scale);
  const position = useWorkspaceStore((s) => s.position);
  const selectedIdx = useWorkspaceStore((s) => s.selectedRegionIndex);
  const drawMode = useWorkspaceStore((s) => s.drawMode);
  const showMask = useWorkspaceStore((s) => s.showMask);
  const showOriginal = useWorkspaceStore((s) => s.showOriginal);
  const { setScale, setPosition, selectRegion } = useWorkspaceStore();
  const completed = usePipelineStore((s) => s.completedStages);

  // Resize observer
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => {
      setContainerSize({
        width: entry.contentRect.width,
        height: entry.contentRect.height,
      });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Load original image from IndexedDB
  useEffect(() => {
    (async () => {
      const db = await libraryDb();
      const allPages = await db.getAll("pages");
      const match = allPages.find((p) => p.serverPageId === pageId);
      if (match?.originalBlob) {
        const img = new window.Image();
        img.src = URL.createObjectURL(match.originalBlob);
        img.onload = () => setImage(img);
      }
    })();
  }, [pageId]);

  // Load artifacts when stages complete
  useEffect(() => {
    if (completed.has("detect")) {
      api.getArtifactJson<DetectionResponse>(pageId, "detect").then((d) => {
        setRegions(d.regions);
        onRegionsChange(d.regions);
      }).catch(() => {});

      api.getMask(pageId).then((blob) => {
        const img = new window.Image();
        img.src = URL.createObjectURL(blob);
        img.onload = () => setMaskImage(img);
      }).catch(() => {});
    }
    if (completed.has("render")) {
      api.getArtifactBlob(pageId, "render").then((blob) => {
        const img = new window.Image();
        img.src = URL.createObjectURL(blob);
        img.onload = () => setRenderImage(img);
      }).catch(() => {});
    }
  }, [pageId, completed, onRegionsChange]);

  // Fit to viewport
  useEffect(() => {
    if (!image) return;
    const scaleX = containerSize.width / image.width;
    const scaleY = containerSize.height / image.height;
    const fitScale = Math.min(scaleX, scaleY, 1);
    setScale(fitScale);
    setPosition({
      x: (containerSize.width - image.width * fitScale) / 2,
      y: (containerSize.height - image.height * fitScale) / 2,
    });
  }, [image, containerSize, setScale, setPosition]);

  const handleWheel = useCallback((e: Konva.KonvaEventObject<WheelEvent>) => {
    e.evt.preventDefault();
    const stage = stageRef.current;
    if (!stage) return;
    const pointer = stage.getPointerPosition()!;
    const oldScale = scale;
    const newScale = e.evt.deltaY < 0 ? oldScale * 1.1 : oldScale / 1.1;
    const clampedScale = Math.max(0.1, Math.min(5, newScale));
    setScale(clampedScale);
    setPosition({
      x: pointer.x - (pointer.x - position.x) * (clampedScale / oldScale),
      y: pointer.y - (pointer.y - position.y) * (clampedScale / oldScale),
    });
  }, [scale, position, setScale, setPosition]);

  const displayImage = showOriginal ? image : (renderImage ?? image);

  // Draw mode handlers
  const handleMouseDown = useCallback((_e: Konva.KonvaEventObject<MouseEvent>) => {
    if (!drawMode || !image) return;
    const stage = stageRef.current!;
    const pos = stage.getPointerPosition()!;
    const imgX = (pos.x - position.x) / scale / image.width;
    const imgY = (pos.y - position.y) / scale / image.height;
    setDrawStart({ x: imgX, y: imgY });
  }, [drawMode, image, position, scale]);

  const handleMouseMove = useCallback((_e: Konva.KonvaEventObject<MouseEvent>) => {
    if (!drawStart || !image) return;
    const stage = stageRef.current!;
    const pos = stage.getPointerPosition()!;
    const imgX = (pos.x - position.x) / scale / image.width;
    const imgY = (pos.y - position.y) / scale / image.height;
    setDrawRect({
      x: Math.min(drawStart.x, imgX) * image.width,
      y: Math.min(drawStart.y, imgY) * image.height,
      w: Math.abs(imgX - drawStart.x) * image.width,
      h: Math.abs(imgY - drawStart.y) * image.height,
    });
  }, [drawStart, image, position, scale]);

  const handleMouseUp = useCallback(() => {
    if (!drawStart || !image) { setDrawStart(null); setDrawRect(null); return; }
    const stage = stageRef.current!;
    const pos = stage.getPointerPosition()!;
    const imgX = (pos.x - position.x) / scale / image.width;
    const imgY = (pos.y - position.y) / scale / image.height;

    const x0 = Math.min(drawStart.x, imgX);
    const y0 = Math.min(drawStart.y, imgY);
    const x1 = Math.max(drawStart.x, imgX);
    const y1 = Math.max(drawStart.y, imgY);

    if (x1 - x0 > 0.01 && y1 - y0 > 0.01) {
      const newRegion: TextRegion = {
        boundingBox: [x0, y0, x1, y1],
        contourPoints: [],
        regionType: "bubble",
        blockType: "text",
        confidence: 1.0,
        fontHints: null,
      };
      const updated = [...regions, newRegion];
      setRegions(updated);
      onRegionsChange(updated);
      selectRegion(updated.length - 1);
    }
    setDrawStart(null);
    setDrawRect(null);
  }, [drawStart, image, position, scale, regions, onRegionsChange, selectRegion]);

  return (
    <div ref={containerRef} className="h-full w-full overflow-hidden">
      <Stage
        ref={stageRef}
        width={containerSize.width}
        height={containerSize.height}
        scaleX={scale}
        scaleY={scale}
        x={position.x}
        y={position.y}
        draggable={!drawMode}
        onDragEnd={(e) => setPosition({ x: e.target.x(), y: e.target.y() })}
        onWheel={handleWheel}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
      >
        <Layer>
          {displayImage && <KImage image={displayImage} />}
          {showMask && maskImage && image && (
            <KImage image={maskImage} width={image.width} height={image.height} opacity={0.3} />
          )}
        </Layer>
        <Layer>
          {image && regions.map((r, i) => (
            <RegionOverlay
              key={i}
              region={r}
              index={i}
              selected={selectedIdx === i}
              onSelect={(idx) => { selectRegion(idx); onRegionSelect(idx, regions); }}
              imageWidth={image.width}
              imageHeight={image.height}
            />
          ))}
          {drawRect && (
            <Rect x={drawRect.x} y={drawRect.y} width={drawRect.w} height={drawRect.h}
              stroke="#3b82f6" strokeWidth={2} dash={[4, 4]} />
          )}
        </Layer>
      </Stage>
    </div>
  );
}
