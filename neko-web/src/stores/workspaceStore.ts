import { create } from "zustand";

export interface RegionFilter {
  bubble: boolean;
  caption: boolean;
  sfx: boolean;
  minConfidence: number;
}

export type CanvasTool = "pan" | "draw" | "type";

interface WorkspaceState {
  pageId: string | null;
  scale: number;
  position: { x: number; y: number };
  selectedRegionIndex: number | null;
  drawMode: boolean;
  fitRequestId: number;
  regionFilter: RegionFilter;
  tool: CanvasTool;
  regionPinned: boolean;
  detectionTuningOpen: boolean;

  setPageId: (id: string | null) => void;
  setScale: (scale: number) => void;
  setPosition: (pos: { x: number; y: number }) => void;
  selectRegion: (index: number | null) => void;
  toggleDrawMode: () => void;
  resetView: () => void;
  setRegionFilter: (patch: Partial<RegionFilter>) => void;
  setTool: (tool: CanvasTool) => void;
  zoomIn: () => void;
  zoomOut: () => void;
  fitPage: () => void;
  setRegionPinned: (v: boolean) => void;
  setDetectionTuningOpen: (v: boolean) => void;
}

const ZOOM_FACTOR = 1.2;
const MIN_SCALE = 0.1;
const MAX_SCALE = 8;

export const useWorkspaceStore = create<WorkspaceState>()((set) => ({
  pageId: null,
  scale: 1,
  position: { x: 0, y: 0 },
  selectedRegionIndex: null,
  drawMode: false,
  fitRequestId: 0,
  regionFilter: { bubble: true, caption: true, sfx: true, minConfidence: 0 },
  tool: "pan",
  regionPinned: false,
  detectionTuningOpen: false,

  setPageId: (id) => set({ pageId: id }),
  setScale: (scale) => set({ scale }),
  setPosition: (position) => set({ position }),
  selectRegion: (index) => set({ selectedRegionIndex: index }),
  toggleDrawMode: () => set((s) => ({ drawMode: !s.drawMode })),
  resetView: () => set((s) => ({ fitRequestId: s.fitRequestId + 1 })),
  setRegionFilter: (patch) => set((s) => ({ regionFilter: { ...s.regionFilter, ...patch } })),
  setTool: (tool) => set({ tool, drawMode: tool === "draw" }),
  zoomIn: () => set((s) => ({ scale: Math.min(MAX_SCALE, s.scale * ZOOM_FACTOR) })),
  zoomOut: () => set((s) => ({ scale: Math.max(MIN_SCALE, s.scale / ZOOM_FACTOR) })),
  fitPage: () => set((s) => ({ fitRequestId: s.fitRequestId + 1 })),
  setRegionPinned: (v) => set({ regionPinned: v }),
  setDetectionTuningOpen: (v) => set({ detectionTuningOpen: v }),
}));
