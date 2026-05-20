import { create } from "zustand";

export interface RegionFilter {
  bubble: boolean;
  caption: boolean;
  sfx: boolean;
  minConfidence: number;
}

interface WorkspaceState {
  pageId: string | null;
  scale: number;
  position: { x: number; y: number };
  selectedRegionIndex: number | null;
  drawMode: boolean;
  fitRequestId: number;
  regionFilter: RegionFilter;

  setPageId: (id: string | null) => void;
  setScale: (scale: number) => void;
  setPosition: (pos: { x: number; y: number }) => void;
  selectRegion: (index: number | null) => void;
  toggleDrawMode: () => void;
  resetView: () => void;
  setRegionFilter: (patch: Partial<RegionFilter>) => void;
}

export const useWorkspaceStore = create<WorkspaceState>()((set) => ({
  pageId: null,
  scale: 1,
  position: { x: 0, y: 0 },
  selectedRegionIndex: null,
  drawMode: false,
  fitRequestId: 0,
  regionFilter: { bubble: true, caption: true, sfx: true, minConfidence: 0 },

  setPageId: (id) => set({ pageId: id }),
  setScale: (scale) => set({ scale }),
  setPosition: (position) => set({ position }),
  selectRegion: (index) => set({ selectedRegionIndex: index }),
  toggleDrawMode: () => set((s) => ({ drawMode: !s.drawMode })),
  resetView: () => set((s) => ({ fitRequestId: s.fitRequestId + 1 })),
  setRegionFilter: (patch) => set((s) => ({ regionFilter: { ...s.regionFilter, ...patch } })),
}));
