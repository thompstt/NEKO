import { create } from "zustand";
import type { TextOverride } from "../api/types";

// ---- Action types for undo/redo ----

interface TextEditAction {
  type: "text_edit";
  regionIndex: number;
  prev: TextOverride | undefined;
  next: TextOverride;
}

interface StageRunAction {
  type: "stage_run";
  stage: string;
  prevStages: string[];
  nextStages: string[];
}

interface LayerToggleAction {
  type: "layer_toggle";
  layer: string;
  prev: boolean;
  next: boolean;
}

type Action = TextEditAction | StageRunAction | LayerToggleAction;

// ---- Layer definitions ----

export const LAYER_NAMES = ["original", "inpaint", "detection", "mask", "text"] as const;
export type LayerName = (typeof LAYER_NAMES)[number];

// ---- Store ----

interface EditorState {
  overrides: Record<number, TextOverride>;
  layers: Record<LayerName, boolean>;
  undoStack: Action[];
  redoStack: Action[];
  dirty: boolean;
  activeFont: string;
  activeFontSize: number | null;

  setOverride: (override: TextOverride) => void;
  setOcrOverride: (regionIndex: number, text: string) => void;
  setTranslationOverride: (regionIndex: number, text: string) => void;
  removeOverride: (regionIndex: number) => void;
  loadOverrides: (overrides: TextOverride[]) => void;
  toggleLayer: (layer: LayerName) => void;
  setLayerVisible: (layer: LayerName, visible: boolean) => void;
  pushStageAction: (stage: string, prevStages: string[], nextStages: string[]) => void;
  undo: () => void;
  redo: () => void;
  clearDirty: () => void;
  setActiveFont: (font: string) => void;
  setActiveFontSize: (size: number | null) => void;
  reset: () => void;
}

const defaultLayers: Record<LayerName, boolean> = {
  original: true,
  inpaint: true,
  detection: true,
  mask: false,
  text: true,
};

export const useEditorStore = create<EditorState>()((set, get) => ({
  overrides: {},
  layers: { ...defaultLayers },
  undoStack: [],
  redoStack: [],
  dirty: false,
  activeFont: "Comic Neue",
  activeFontSize: null,

  setOverride: (override) => {
    const prev = get().overrides[override.regionIndex];
    set((s) => ({
      overrides: { ...s.overrides, [override.regionIndex]: override },
      undoStack: [...s.undoStack, { type: "text_edit", regionIndex: override.regionIndex, prev, next: override }],
      redoStack: [],
      dirty: true,
    }));
  },

  setOcrOverride: (regionIndex, text) => {
    const prev = get().overrides[regionIndex];
    const next: TextOverride = { ...(prev ?? { regionIndex }), regionIndex, text };
    get().setOverride(next);
  },

  setTranslationOverride: (regionIndex, text) => {
    const prev = get().overrides[regionIndex];
    const next: TextOverride = { ...(prev ?? { regionIndex }), regionIndex, text };
    get().setOverride(next);
  },

  removeOverride: (regionIndex) => {
    const prev = get().overrides[regionIndex];
    if (!prev) return;
    set((s) => {
      const next = { ...s.overrides };
      delete next[regionIndex];
      return {
        overrides: next,
        undoStack: [...s.undoStack, {
          type: "text_edit",
          regionIndex,
          prev,
          next: { regionIndex } as TextOverride,
        }],
        redoStack: [],
        dirty: true,
      };
    });
  },

  loadOverrides: (overrides) => {
    const map: Record<number, TextOverride> = {};
    for (const o of overrides) map[o.regionIndex] = o;
    set({ overrides: map, dirty: false });
  },

  toggleLayer: (layer) => {
    const prev = get().layers[layer];
    set((s) => ({
      layers: { ...s.layers, [layer]: !prev },
      undoStack: [...s.undoStack, { type: "layer_toggle", layer, prev, next: !prev }],
      redoStack: [],
    }));
  },

  setLayerVisible: (layer, visible) => {
    set((s) => ({
      layers: { ...s.layers, [layer]: visible },
    }));
  },

  pushStageAction: (stage, prevStages, nextStages) => {
    set((s) => ({
      undoStack: [...s.undoStack, { type: "stage_run", stage, prevStages, nextStages }],
      redoStack: [],
    }));
  },

  undo: () => {
    const { undoStack } = get();
    if (undoStack.length === 0) return;
    const action = undoStack[undoStack.length - 1];

    set((s) => {
      const newUndo = s.undoStack.slice(0, -1);
      const newRedo = [...s.redoStack, action];

      if (action.type === "text_edit") {
        const next = { ...s.overrides };
        if (action.prev) {
          next[action.regionIndex] = action.prev;
        } else {
          delete next[action.regionIndex];
        }
        return { overrides: next, undoStack: newUndo, redoStack: newRedo, dirty: true };
      }

      if (action.type === "layer_toggle") {
        return {
          layers: { ...s.layers, [action.layer]: action.prev },
          undoStack: newUndo,
          redoStack: newRedo,
        };
      }

      return { undoStack: newUndo, redoStack: newRedo };
    });
  },

  redo: () => {
    const { redoStack } = get();
    if (redoStack.length === 0) return;
    const action = redoStack[redoStack.length - 1];

    set((s) => {
      const newRedo = s.redoStack.slice(0, -1);
      const newUndo = [...s.undoStack, action];

      if (action.type === "text_edit") {
        return {
          overrides: { ...s.overrides, [action.regionIndex]: action.next },
          undoStack: newUndo,
          redoStack: newRedo,
          dirty: true,
        };
      }

      if (action.type === "layer_toggle") {
        return {
          layers: { ...s.layers, [action.layer]: action.next },
          undoStack: newUndo,
          redoStack: newRedo,
        };
      }

      return { undoStack: newUndo, redoStack: newRedo };
    });
  },

  clearDirty: () => set({ dirty: false }),

  setActiveFont: (font) => set({ activeFont: font }),
  setActiveFontSize: (size) => set({ activeFontSize: size }),

  reset: () => set({
    overrides: {},
    layers: { ...defaultLayers },
    undoStack: [],
    redoStack: [],
    dirty: false,
    activeFont: "Comic Neue",
    activeFontSize: null,
  }),
}));
