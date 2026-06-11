import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Stage, Layer, Image as KImage, Rect } from "react-konva";
import type Konva from "konva";
import { useWorkspaceStore } from "../../stores/workspaceStore";
import { usePipelineStore } from "../../stores/pipelineStore";
import { api } from "../../api/client";
import { libraryDb } from "../../db/libraryDb";
import type { TextRegion, TranslatedText, TranslationResponse } from "../../api/types";
import RegionOverlay from "./RegionOverlay";
import TextLayer from "./TextLayer";
import { useEditorStore } from "../../stores/editorStore";

interface Props {
  pageId: string;
  regions: TextRegion[];
  onRegionSelect: (index: number | null, regions: TextRegion[]) => void;
  onRegionsChange: (regions: TextRegion[]) => void;
  onImageLoad?: (size: { width: number; height: number }) => void;
  children?: React.ReactNode;
}

export default function Canvas({ pageId, regions, onRegionSelect, onRegionsChange, onImageLoad, children }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<Konva.Stage>(null);
  const overlayRef = useRef<HTMLDivElement>(null);
  const fitScaleRef = useRef(1);
  const transformRef = useRef({ scale: 1, x: 0, y: 0 });
  const rafRef = useRef(0);

  const [containerSize, setContainerSize] = useState({ width: 800, height: 600 });
  const [image, setImage] = useState<HTMLImageElement | null>(null);
  const [maskImage, setMaskImage] = useState<HTMLImageElement | null>(null);
  const [inpaintImage, setInpaintImage] = useState<HTMLImageElement | null>(null);
  const [translations, setTranslations] = useState<TranslatedText[]>([]);
  const [drawStart, setDrawStart] = useState<{ x: number; y: number } | null>(null);
  const [drawRect, setDrawRect] = useState<{ x: number; y: number; w: number; h: number } | null>(null);

  const selectedIdx = useWorkspaceStore((s) => s.selectedRegionIndex);
  const drawMode = useWorkspaceStore((s) => s.drawMode);
  const fitRequestId = useWorkspaceStore((s) => s.fitRequestId);
  const regionFilter = useWorkspaceStore((s) => s.regionFilter);
  const setScale = useWorkspaceStore((s) => s.setScale);
  const setPosition = useWorkspaceStore((s) => s.setPosition);
  const selectRegion = useWorkspaceStore((s) => s.selectRegion);
  const completed = usePipelineStore((s) => s.completedStages);
  const layerVisible = useEditorStore((s) => s.layers);

  // ---- Imperative transform helpers (no React state, no re-renders) ----

  const syncOverlay = useCallback(() => {
    const el = overlayRef.current;
    if (!el) return;
    const { scale, x, y } = transformRef.current;
    el.style.transform = `translate(${x}px,${y}px) scale(${scale})`;
    el.style.setProperty("--canvas-scale", String(scale));
  }, []);

  const applyTransform = useCallback(() => {
    const stage = stageRef.current;
    if (!stage) return;
    const { scale, x, y } = transformRef.current;
    stage.scaleX(scale);
    stage.scaleY(scale);
    stage.x(x);
    stage.y(y);
    stage.batchDraw();
    syncOverlay();
  }, [syncOverlay]);

  const flushToStore = useCallback(() => {
    const { scale, x, y } = transformRef.current;
    setScale(scale);
    setPosition({ x, y });
  }, [setScale, setPosition]);

  const scheduleFlush = useCallback(() => {
    cancelAnimationFrame(rafRef.current);
    rafRef.current = requestAnimationFrame(flushToStore);
  }, [flushToStore]);

  // Clean up pending RAF on unmount
  useEffect(() => () => cancelAnimationFrame(rafRef.current), []);

  // ---- Reset on page switch ----
  useEffect(() => {
    setImage(null);
    setMaskImage(null);
    setInpaintImage(null);
    setTranslations([]);
    selectRegion(null);
  }, [pageId]);

  // ---- Resize observer ----
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => {
      setContainerSize({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (image) onImageLoad?.({ width: image.naturalWidth, height: image.naturalHeight });
  }, [image, onImageLoad]);

  // ---- Load original image from IndexedDB ----
  useEffect(() => {
    let url: string | null = null;
    let cancelled = false;
    (async () => {
      const db = await libraryDb();
      const allPages = await db.getAll("pages");
      const match = allPages.find((p) => p.serverPageId === pageId);
      if (cancelled || !match?.originalBlob) return;
      url = URL.createObjectURL(match.originalBlob);
      const img = new window.Image();
      img.src = url;
      img.onload = () => { if (!cancelled) setImage(img); };
    })();
    return () => { cancelled = true; if (url) URL.revokeObjectURL(url); };
  }, [pageId]);

  const hasDetect = completed.has("detect");
  const hasTranslate = completed.has("translate");
  const hasInpaint = completed.has("inpaint");
  const detectVersion = usePipelineStore((s) => s.stageVersions.detect);
  const translateVersion = usePipelineStore((s) => s.stageVersions.translate);
  const inpaintVersion = usePipelineStore((s) => s.stageVersions.inpaint);

  useEffect(() => {
    if (!hasDetect) { setMaskImage(null); return; }
    let url: string | null = null;
    let cancelled = false;
    api.getMask(pageId).then((blob) => {
      if (cancelled) return;
      url = URL.createObjectURL(blob);
      const img = new window.Image();
      img.src = url;
      img.onload = () => { if (!cancelled) setMaskImage(img); };
    }).catch(() => {});
    return () => { cancelled = true; if (url) URL.revokeObjectURL(url); };
  }, [pageId, hasDetect, detectVersion]);

  useEffect(() => {
    if (!hasTranslate) { setTranslations([]); return; }
    let cancelled = false;
    api.getArtifactJson<TranslationResponse>(pageId, "translate").then((d) => {
      if (!cancelled) setTranslations(d.translations);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, [pageId, hasTranslate, translateVersion]);

  useEffect(() => {
    if (!hasInpaint) { setInpaintImage(null); return; }
    let url: string | null = null;
    let cancelled = false;
    api.getArtifactBlob(pageId, "inpaint").then((blob) => {
      if (cancelled) return;
      url = URL.createObjectURL(blob);
      const img = new window.Image();
      img.onload = () => { if (!cancelled) setInpaintImage(img); };
      img.src = url;
    }).catch(() => {});
    return () => { cancelled = true; if (url) URL.revokeObjectURL(url); };
  }, [pageId, hasInpaint, inpaintVersion]);

  // ---- Fit to page (imperative) ----
  useLayoutEffect(() => {
    if (!image) return;
    const fitScale = Math.min(containerSize.height / image.height, 1);
    fitScaleRef.current = fitScale;
    transformRef.current = {
      scale: fitScale,
      x: (containerSize.width - image.width * fitScale) / 2,
      y: (containerSize.height - image.height * fitScale) / 2,
    };
    applyTransform();
    flushToStore();
  }, [image, containerSize, fitRequestId, applyTransform, flushToStore]);

  // ---- Respond to external store changes (toolbar zoom buttons) ----
  useEffect(() => {
    const unsub = useWorkspaceStore.subscribe((state, prev) => {
      const ref = transformRef.current;
      let changed = false;
      if (state.scale !== prev.scale && state.scale !== ref.scale) {
        ref.scale = state.scale;
        changed = true;
      }
      if (state.position !== prev.position && (state.position.x !== ref.x || state.position.y !== ref.y)) {
        ref.x = state.position.x;
        ref.y = state.position.y;
        changed = true;
      }
      if (changed) applyTransform();
    });
    return unsub;
  }, [applyTransform]);

  // ---- Wheel zoom (fully imperative, zero React re-renders) ----
  const handleWheel = useCallback((e: Konva.KonvaEventObject<WheelEvent>) => {
    e.evt.preventDefault();
    const stage = stageRef.current;
    if (!stage) return;
    const pointer = stage.getPointerPosition()!;
    const { scale: oldScale, x: oldX, y: oldY } = transformRef.current;
    const raw = e.evt.deltaY < 0 ? oldScale * 1.1 : oldScale / 1.1;
    const clamped = Math.max(fitScaleRef.current, Math.min(5, raw));
    const ratio = clamped / oldScale;
    transformRef.current = {
      scale: clamped,
      x: pointer.x - (pointer.x - oldX) * ratio,
      y: pointer.y - (pointer.y - oldY) * ratio,
    };
    applyTransform();
    scheduleFlush();
  }, [applyTransform, scheduleFlush]);

  // ---- Pan: sync overlay every frame during drag ----
  const handleDragMove = useCallback(() => {
    const stage = stageRef.current;
    if (!stage) return;
    transformRef.current.x = stage.x();
    transformRef.current.y = stage.y();
    syncOverlay();
  }, [syncOverlay]);

  const handleDragEnd = useCallback(() => {
    const stage = stageRef.current;
    if (!stage) return;
    transformRef.current.x = stage.x();
    transformRef.current.y = stage.y();
    syncOverlay();
    flushToStore();
  }, [syncOverlay, flushToStore]);

  // ---- Draw mode ----
  const screenToImg = useCallback((pos: { x: number; y: number }) => ({
    x: (pos.x - transformRef.current.x) / transformRef.current.scale,
    y: (pos.y - transformRef.current.y) / transformRef.current.scale,
  }), []);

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

  const handleStageClick = useCallback((e: Konva.KonvaEventObject<MouseEvent | TouchEvent>) => {
    if (drawMode) return;
    if (e.target === e.target.getStage()) selectRegion(null);
  }, [drawMode, selectRegion]);

  const handleRegionSelect = useCallback((idx: number) => {
    selectRegion(idx);
    onRegionSelect(idx, regions);
  }, [selectRegion, onRegionSelect, regions]);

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
      onRegionsChange(updated);
      selectRegion(updated.length - 1);
    }
    setDrawStart(null);
    setDrawRect(null);
  }, [drawStart, image, screenToImg, regions, onRegionsChange, selectRegion]);

  return (
    <div ref={containerRef} className="relative h-full w-full overflow-hidden bg-paper-dk/30">
      <Stage
        ref={stageRef}
        width={containerSize.width}
        height={containerSize.height}
        draggable={!drawMode}
        onDragMove={handleDragMove}
        onDragEnd={handleDragEnd}
        onWheel={handleWheel}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onClick={handleStageClick}
        onTap={handleStageClick}
      >
        <Layer>
          {layerVisible.original && image && <KImage image={image} listening={false} />}
          {layerVisible.inpaint && inpaintImage && image && (
            <KImage image={inpaintImage} width={image.width} height={image.height} listening={false} />
          )}
          {layerVisible.mask && maskImage && image && (
            <KImage image={maskImage} width={image.width} height={image.height} opacity={0.3} listening={false} />
          )}
        </Layer>
        <Layer>
          {layerVisible.detection && image && regions.map((r, i) => {
            const typeOk = regionFilter[r.regionType];
            const confOk = r.confidence >= regionFilter.minConfidence;
            if (!typeOk || !confOk) return null;
            return (
              <RegionOverlay
                key={i}
                region={r}
                index={i}
                selected={selectedIdx === i}
                onSelect={handleRegionSelect}
                imageWidth={image.width}
                imageHeight={image.height}
              />
            );
          })}
          {drawRect && (
            <Rect x={drawRect.x} y={drawRect.y} width={drawRect.w} height={drawRect.h}
              stroke="#3b82f6" strokeWidth={2} dash={[4, 4]} />
          )}
        </Layer>
        <Layer pixelRatio={1}>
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
      <div
        ref={overlayRef}
        className="absolute top-0 left-0 pointer-events-none"
        style={{ transformOrigin: "0 0", willChange: "transform" }}
      >
        {children}
      </div>
    </div>
  );
}
