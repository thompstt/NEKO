import { create } from "zustand";

interface WorkspaceState {
  pageId: string | null;
  scale: number;
  position: { x: number; y: number };
  selectedRegionIndex: number | null;
  drawMode: boolean;
  showMask: boolean;
  showOriginal: boolean;

  setPageId: (id: string | null) => void;
  setScale: (scale: number) => void;
  setPosition: (pos: { x: number; y: number }) => void;
  selectRegion: (index: number | null) => void;
  toggleDrawMode: () => void;
  toggleMask: () => void;
  toggleOriginal: () => void;
  resetView: () => void;
}

export const useWorkspaceStore = create<WorkspaceState>()((set) => ({
  pageId: null,
  scale: 1,
  position: { x: 0, y: 0 },
  selectedRegionIndex: null,
  drawMode: false,
  showMask: false,
  showOriginal: true,

  setPageId: (id) => set({ pageId: id }),
  setScale: (scale) => set({ scale }),
  setPosition: (position) => set({ position }),
  selectRegion: (index) => set({ selectedRegionIndex: index }),
  toggleDrawMode: () => set((s) => ({ drawMode: !s.drawMode })),
  toggleMask: () => set((s) => ({ showMask: !s.showMask })),
  toggleOriginal: () => set((s) => ({ showOriginal: !s.showOriginal })),
  resetView: () => set({ scale: 1, position: { x: 0, y: 0 } }),
}));
