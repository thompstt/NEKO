// neko-web/src/components/settings/ModelsTab.tsx
import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useToastStore } from "../../stores/toastStore";
import { EventStream } from "../../api/eventStream";
import type { ModelInfo, ServerEvent } from "../../api/types";

const STAGE_ORDER = ["detect", "ocr", "translate", "inpaint", "render"];

function ModelRow({ model, onAction }: { model: ModelInfo; onAction: () => void }) {
  const toast = useToastStore((s) => s.show);

  const handleDownload = async () => {
    try {
      await api.downloadModel(model.id);
      onAction();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  const handleCancel = async () => {
    try {
      await api.cancelDownload(model.id);
      onAction();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  const handleDeleteCache = async () => {
    try {
      await api.deleteModelCache(model.id);
      onAction();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  const handleDelete = async () => {
    try {
      await api.deleteModel(model.id);
      onAction();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  return (
    <div className="flex items-center gap-3 rounded bg-neutral-800 px-3 py-2">
      <div className="flex-1 min-w-0">
        <div className="truncate text-sm">{model.filename}</div>
        <div className="truncate text-xs text-neutral-500">{model.repoId}</div>
      </div>
      <span className="shrink-0 text-xs text-neutral-400">{model.status}</span>
      {model.status === "downloading" && model.downloadProgress != null && (
        <div className="w-20 shrink-0">
          <div className="h-1.5 overflow-hidden rounded bg-neutral-700">
            <div
              className="h-full bg-blue-500 transition-all"
              style={{ width: `${(model.downloadProgress * 100).toFixed(0)}%` }}
            />
          </div>
        </div>
      )}
      <div className="flex shrink-0 gap-1">
        {model.status === "not_downloaded" && (
          <button onClick={handleDownload} className="rounded bg-blue-600 px-2 py-1 text-xs hover:bg-blue-700">Download</button>
        )}
        {model.status === "downloading" && (
          <button onClick={handleCancel} className="rounded bg-yellow-600 px-2 py-1 text-xs hover:bg-yellow-700">Cancel</button>
        )}
        {model.status === "ready" && (
          <button onClick={handleDeleteCache} className="rounded bg-neutral-600 px-2 py-1 text-xs hover:bg-neutral-700">Delete Cache</button>
        )}
        {!model.builtin && (
          <button onClick={handleDelete} className="rounded bg-red-700 px-2 py-1 text-xs hover:bg-red-800">Remove</button>
        )}
      </div>
    </div>
  );
}

export default function ModelsTab() {
  const queryClient = useQueryClient();
  const { data: models } = useQuery({
    queryKey: ["models"],
    queryFn: api.listModels,
    refetchInterval: 5000,
  });

  const streamRef = useRef<EventStream | null>(null);

  useEffect(() => {
    const es = new EventStream();
    streamRef.current = es;
    es.onEvent = (event: ServerEvent) => {
      if (
        event.type === "model_download_progress" ||
        event.type === "model_download_complete" ||
        event.type === "model_download_error" ||
        event.type === "model_download_cancelled"
      ) {
        queryClient.invalidateQueries({ queryKey: ["models"] });
      }
    };
    es.connect();
    return () => es.disconnect();
  }, [queryClient]);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["models"] });

  const grouped = STAGE_ORDER.map((stage) => ({
    stage,
    models: (models ?? []).filter((m) => m.stage === stage),
  })).filter((g) => g.models.length > 0);

  return (
    <div className="space-y-6">
      {grouped.map(({ stage, models: stageModels }) => (
        <div key={stage}>
          <h3 className="mb-2 text-sm font-semibold uppercase text-neutral-400">{stage}</h3>
          <div className="space-y-1">
            {stageModels.map((m) => (
              <ModelRow key={m.id} model={m} onAction={refresh} />
            ))}
          </div>
        </div>
      ))}
      {!models && <p className="text-sm text-neutral-500">Loading models...</p>}
    </div>
  );
}
