import { create } from "zustand";

export type ToastKind = "error" | "success" | "info" | "warn";

interface Toast {
  id: number;
  message: string;
  type: ToastKind;
  detail?: string;
}

interface ToastState {
  toasts: Toast[];
  show: (message: string, type?: ToastKind, detail?: string) => void;
  dismiss: (id: number) => void;
}

let nextId = 0;

export const useToastStore = create<ToastState>()((set) => ({
  toasts: [],

  show: (message, type = "info", detail) => {
    const id = nextId++;
    set((s) => ({ toasts: [...s.toasts, { id, message, type, detail }] }));
    setTimeout(() => {
      set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
    }, 5000);
  },

  dismiss: (id) =>
    set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}));
