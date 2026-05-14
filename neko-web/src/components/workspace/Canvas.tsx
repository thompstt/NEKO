import { useCallback, useEffect, useRef, useState } from "react";
import { Stage, Layer, Image as KImage, Rect } from "react-konva";
import type Konva from "konva";
import { useWorkspaceStore } from "../../stores/workspaceStore";
import { usePipelineStore } from "../../stores/pipelineStore";
import { api } from "../../api/client";
import { libraryDb } from "../../db/libraryDb";
import type { TextRegion, DetectionResponse, TranslatedText, TranslationResponse } from "../../api/types";
import RegionOverlay from "./RegionOverlay";
import TextLayer from "./TextLayer";
import { useEditorStore } from "../../stores/editorStore";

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
  const [inpaintImage, setInpaintImage] = useState<HTMLImageElement | null>(null);
  const [regions, setRegions] = useState<TextRegion[]>([]);
  const [translations, setTranslations] = useState<TranslatedText[]>([]);
  const [drawStart, setDrawStart] = useState<{ x: number; y: number } | null>(null);
  const [drawRect, setDrawRect] = useState<{ x: number; y: number; w: number; h: number } | null>(null);

  const scale = useWorkspaceStore((s) => s.scale);
  const position = useWorkspaceStore((s) => s.position);
  const selectedIdx = useWorkspaceStore((s) => s.selectedRegionIndex);
  const drawMode = useWorkspaceStore((s) => s.drawMode);
  const { setScale, setPosition, selectRegion } = useWorkspaceStore();
  const completed = usePipelineStore((s) => s.completedStages);
  const layerVisible = useEditorStore((s) => s.layers);

  // Reset all artifact state when switching pages
  useEffect(() => {
    setImage(null);
    setMaskImage(null);
    setInpaintImage(null);
    setRegions([]);
    setTranslations([]);
    onRegionsChange([]);
    selectRegion(null);
  }, [pageId]);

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
    if (completed.has("translate")) {
      api.getArtifactJson<TranslationResponse>(pageId, "translate").then((d) => {
        setTranslations(d.translations);
      }).catch(() => {});
    }
    if (completed.has("inpaint")) {
      api.getArtifactBlob(pageId, "inpaint").then((blob) => {
        const img = new window.Image();
        img.onload = () => setInpaintImage(img);
        img.src = URL.createObjectURL(blob);
      }).catch(() => {});
    }
    if (completed.has("render")) {
      // render artifact reserved for future render layer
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

  // Draw mode handlers — coords in absolute image pixels (matching server format)
  const screenToImg = useCallback((pos: { x: number; y: number }) => ({
    x: (pos.x - position.x) / scale,
    y: (pos.y - position.y) / scale,
  }), [position, scale]);

  const handleMouseDown = useCallback((_e: Konva.KonvaEventObject<MouseEvent>) => {
    if (!drawMode || !image) return;
    const stage = stageRef.current!;
    const pos = screenToImg(stage.getPointerPosition()!);
    setDrawStart(pos);
  }, [drawMode, image, screenToImg]);

  const handleMouseMove = useCallback((_e: Konva.KonvaEventObject<MouseEvent>) => {
    if (!drawStart || !image) return;
    const stage = stageRef.current!;
    const pos = screenToImg(stage.getPointerPosition()!);
    setDrawRect({
      x: Math.min(drawStart.x, pos.x),
      y: Math.min(drawStart.y, pos.y),
      w: Math.abs(pos.x - drawStart.x),
      h: Math.abs(pos.y - drawStart.y),
    });
  }, [drawStart, image, screenToImg]);

  const handleMouseUp = useCallback(() => {
    if (!drawStart || !image) { setDrawStart(null); setDrawRect(null); return; }
    const stage = stageRef.current!;
    const pos = screenToImg(stage.getPointerPosition()!);

    const x0 = Math.min(drawStart.x, pos.x);
    const y0 = Math.min(drawStart.y, pos.y);
    const x1 = Math.max(drawStart.x, pos.x);
    const y1 = Math.max(drawStart.y, pos.y);

    if (x1 - x0 > 5 && y1 - y0 > 5) {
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
          {/* Original image layer */}
          {layerVisible.original && image && <KImage image={image} />}
          {/* Inpaint layer */}
          {layerVisible.inpaint && inpaintImage && image && (
            <KImage image={inpaintImage} width={image.width} height={image.height} />
          )}
          {/* Mask layer */}
          {layerVisible.mask && maskImage && image && (
            <KImage image={maskImage} width={image.width} height={image.height} opacity={0.3} />
          )}
        </Layer>
        <Layer>
          {/* Detection layer - bounding boxes */}
          {layerVisible.detection && image && regions.map((r, i) => (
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
          {/* Draw mode rect */}
          {drawRect && (
            <Rect x={drawRect.x} y={drawRect.y} width={drawRect.w} height={drawRect.h}
              stroke="#3b82f6" strokeWidth={2} dash={[4, 4]} />
          )}
        </Layer>
        <Layer>
          {/* Text layer */}
          {layerVisible.text && image && translations.length > 0 && (
            <TextLayer
              translations={translations}
              imageWidth={image.width}
              imageHeight={image.height}
              onSelect={(idx) => { selectRegion(idx); onRegionSelect(idx, regions); }}
            />
          )}
        </Layer>
      </Stage>
    </div>
  );
}
