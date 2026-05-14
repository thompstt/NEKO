import { useCallback } from "react";
import { api } from "../api/client";
import { usePipelineStore } from "../stores/pipelineStore";
import { useToastStore } from "../stores/toastStore";
import type { PipelineStage } from "../api/types";

export interface ReconcileResult {
  recovered: number;
}

export async function reconcile(pageId: string): Promise<ReconcileResult> {
  try {
    const detail = await api.getPage(pageId);
    const serverStages = new Set(detail.completedStages as PipelineStage[]);
    const clientStages = usePipelineStore.getState().completedStages;

    let recovered = 0;
    for (const stage of serverStages) {
      if (!clientStages.has(stage)) recovered++;
    }

    if (recovered > 0) {
      usePipelineStore.getState().setCompletedStages(detail.completedStages);
    }

    return { recovered };
  } catch {
    return { recovered: 0 };
  }
}

export function useReconciliation(pageId: string | undefined) {
  const toast = useToastStore((s) => s.show);

  const onReconnected = useCallback(async () => {
    if (!pageId) return;
    const result = await reconcile(pageId);
    if (result.recovered > 0) {
      toast(`Synced ${result.recovered} stage(s) from server`, "info");
    }
  }, [pageId, toast]);

  return { onReconnected };
}
