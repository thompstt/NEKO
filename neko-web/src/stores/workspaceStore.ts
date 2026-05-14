import { create } from "zustand";

interface WorkspaceState {
  pageId: string | null;
  scale: number;
  position: { x: number; y: number };
  selectedRegionIndex: number | null;
  drawMode: boolean;

  setPageId: (id: string | null) => void;
  setScale: (scale: number) => void;
  setPosition: (pos: { x: number; y: number }) => void;
  selectRegion: (index: number | null) => void;
  toggleDrawMode: () => void;
  resetView: () => void;
}

export const useWorkspaceStore = create<WorkspaceState>()((set) => ({
  pageId: null,
  scale: 1,
  position: { x: 0, y: 0 },
  selectedRegionIndex: null,
  drawMode: false,

  setPageId: (id) => set({ pageId: id }),
  setScale: (scale) => set({ scale }),
  setPosition: (position) => set({ position }),
  selectRegion: (index) => set({ selectedRegionIndex: index }),
  toggleDrawMode: () => set((s) => ({ drawMode: !s.drawMode })),
  resetView: () => set({ scale: 1, position: { x: 0, y: 0 } }),
}));
