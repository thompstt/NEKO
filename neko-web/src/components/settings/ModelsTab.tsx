/**
 * ModelsTab — one card per pipeline stage, one row per registered provider.
 *
 * Lifecycle states (the status chip)
 * ──────────────────────────────────
 *   not downloaded  — no cached files
 *   downloading     — actively fetching (progress bar)
 *   downloaded      — cached on disk, not in memory
 *   loading         — being loaded into memory
 *   loaded          — in memory, ready to use
 *   error           — load failed
 *
 * Actions per row
 * ───────────────
 *   trash icon — delete cached files (any time a model is `ready` on disk)
 *   download   — when any model in the bundle is not downloaded
 *   cancel     — while downloading (replaces download)
 *   load       — when downloaded but not loaded; calls
 *                POST /config/providers/{stage}/{name}/load
 *                (primary providers also become active; aux providers just
 *                load — they always run alongside the primary)
 *
 * Note: we used to surface a separate "active" state, but loading is what
 * makes a provider active for its (stage, role). A loaded primary is the
 * active primary; a loaded aux is just loaded. Collapsing the two removes
 * a duplicate signal — the chip is enough.
 *
 * Translation providers live in the Translation tab — they're filtered
 * out of STAGE_DEFS at the top of this file.
 */

import { useEffect } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { STAGE_DEFS } from "../../util/stageDef";
import type { ProviderInfo, ModelInfo, PipelineStage } from "../../api/types";
import InkButton from "../shared/InkButton";
import HankoStamp from "../shared/HankoStamp";
import { useToastStore } from "../../stores/toastStore";

const MODEL_STAGE_DEFS = STAGE_DEFS.filter((s) => s.id !== "translate");

type BundleStatus = "none" | "downloading" | "missing" | "ready";

interface ModelBundle {
  status: BundleStatus;
  models: ModelInfo[];
  /** Fraction 0..1 averaged across in-flight downloads in the bundle. */
  progress: number | null;
}

function bundleFor(provider: ProviderInfo, models: ModelInfo[]): ModelBundle {
  if (!provider.modelIds || provider.modelIds.length === 0) {
    return { status: "none", models: [], progress: null };
  }
  const owned = provider.modelIds
    .map((id) => models.find((m) => m.id === id))
    .filter((m): m is ModelInfo => !!m);
  if (owned.length === 0) {
    return { status: "none", models: [], progress: null };
  }
  const downloading = owned.filter((m) => m.status === "downloading" || m.status === "queued");
  if (downloading.length > 0) {
    const fracs = downloading.map((m) => m.downloadProgress ?? 0);
    const avg = fracs.reduce((a, b) => a + b, 0) / fracs.length;
    return { status: "downloading", models: owned, progress: avg };
  }
  const missing = owned.some((m) => m.status !== "ready");
  return {
    status: missing ? "missing" : "ready",
    models: owned,
    progress: null,
  };
}

export default function ModelsTab() {
  const qc = useQueryClient();
  const toast = useToastStore((s) => s.show);

  const { data: providers = [] } = useQuery({
    queryKey: ["providers"],
    queryFn: api.listProviders,
  });
  const { data: cfg } = useQuery({ queryKey: ["config"], queryFn: api.getConfig });
  const { data: models = [] } = useQuery({
    queryKey: ["models"],
    queryFn: api.listModels,
  });

  // Settings page doesn't subscribe to SSE — poll while any model is
  // downloading and refetch providers to pick up load completion.
  const anyDownloading = models.some(
    (m) => m.status === "downloading" || m.status === "queued",
  );
  const anyLoading = providers.some((p) => p.status === "loading");
  useEffect(() => {
    if (!anyDownloading && !anyLoading) return;
    const i = setInterval(() => {
      qc.invalidateQueries({ queryKey: ["models"] });
      qc.invalidateQueries({ queryKey: ["providers"] });
    }, 1500);
    return () => clearInterval(i);
  }, [anyDownloading, anyLoading, qc]);

  const load = useMutation({
    mutationFn: (p: ProviderInfo) => api.loadProvider(p.stage, p.name),
    onSuccess: (_data, p) => {
      qc.invalidateQueries({ queryKey: ["config"] });
      qc.invalidateQueries({ queryKey: ["providers"] });
      toast(`Loaded ${p.name}`, "info");
    },
    onError: (e) => toast(`Load failed: ${(e as Error).message}`, "error"),
  });

  const download = useMutation({
    mutationFn: async (ids: string[]) => {
      await Promise.all(ids.map((id) => api.downloadModel(id)));
      return ids;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["models"] });
      toast("Download started", "info");
    },
    onError: (e) => toast(`Download failed: ${(e as Error).message}`, "error"),
  });

  const cancel = useMutation({
    mutationFn: async (ids: string[]) => {
      await Promise.all(ids.map((id) => api.cancelDownload(id)));
      return ids;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["models"] });
      toast("Download cancelled", "info");
    },
    onError: (e) => toast(`Cancel failed: ${(e as Error).message}`, "error"),
  });

  const removeCache = useMutation({
    mutationFn: async (ids: string[]) => {
      await Promise.all(ids.map((id) => api.deleteModelCache(id)));
      return ids;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["models"] });
      qc.invalidateQueries({ queryKey: ["providers"] });
      toast("Local model files removed", "info");
    },
    onError: (e) => toast(`Delete failed: ${(e as Error).message}`, "error"),
  });

  const loadingName = load.isPending ? load.variables?.name : null;

  const byStage: Record<PipelineStage, ProviderInfo[]> = MODEL_STAGE_DEFS.reduce(
    (acc, s) => ({ ...acc, [s.id]: providers.filter((p) => p.stage === s.id) }),
    {} as Record<PipelineStage, ProviderInfo[]>,
  );

  return (
    <div className="max-w-[800px]">
      {MODEL_STAGE_DEFS.map((s) => (
        <StageCard
          key={s.id}
          stage={s}
          activePrimary={cfg?.activeProviders?.[s.id] ?? "—"}
          providers={byStage[s.id] ?? []}
          allModels={models}
          onLoad={(p) => load.mutate(p)}
          onDownload={(ids) => download.mutate(ids)}
          onCancel={(ids) => cancel.mutate(ids)}
          onDelete={(ids) => removeCache.mutate(ids)}
          loadingName={loadingName ?? null}
          busyDownload={download.isPending}
          busyCancel={cancel.isPending}
          busyDelete={removeCache.isPending}
        />
      ))}
    </div>
  );
}

interface StageCardProps {
  stage: typeof STAGE_DEFS[number];
  activePrimary: string;
  providers: ProviderInfo[];
  allModels: ModelInfo[];
  onLoad: (p: ProviderInfo) => void;
  onDownload: (modelIds: string[]) => void;
  onCancel: (modelIds: string[]) => void;
  onDelete: (modelIds: string[]) => void;
  loadingName: string | null;
  busyDownload: boolean;
  busyCancel: boolean;
  busyDelete: boolean;
}

/**
 * For each role present in this stage, determine whether at least one
 * provider in that role has its model bundle ready (or is cloud / has no
 * backing model). Returns the list of role names that have no available
 * provider — those are the missing pieces that will break the stage.
 */
function missingRolesIn(providers: ProviderInfo[], allModels: ModelInfo[]): string[] {
  const roles = new Map<string, ProviderInfo[]>();
  for (const p of providers) {
    const list = roles.get(p.role) ?? [];
    list.push(p);
    roles.set(p.role, list);
  }
  const missing: string[] = [];
  for (const [role, group] of roles) {
    const anyReady = group.some((p) => {
      const b = bundleFor(p, allModels);
      return b.status === "ready" || b.status === "none";
    });
    if (!anyReady) missing.push(role);
  }
  return missing;
}

function StageCard({
  stage, activePrimary, providers, allModels,
  onLoad, onDownload, onCancel, onDelete,
  loadingName, busyDownload, busyCancel, busyDelete,
}: StageCardProps) {
  const missing = missingRolesIn(providers, allModels);
  return (
    <section className="bg-cream rounded-[3px] px-6 py-5 mb-5 border border-ink-3/15 shadow-[0_1px_0_rgba(255,255,255,0.5)_inset,0_1px_2px_rgba(60,40,20,0.06)]">
      <header className="flex items-center gap-3.5 mb-4 pb-3 border-b border-ink-3/15">
        <HankoStamp glyph={stage.kanji} color={stage.hex} size={38} />
        <div className="flex-1">
          <div className="font-serif text-[18px] font-semibold">{stage.label}</div>
          <div className="font-serif italic text-[11px] text-ink-3 mt-0.5">
            {providers.length} provider{providers.length === 1 ? "" : "s"}
            {activePrimary !== "—" && ` · primary: ${activePrimary}`}
          </div>
        </div>
        {missing.length > 0 && (
          <span
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[3px] border font-serif italic text-[11px] whitespace-nowrap"
            style={{
              color: "var(--color-hanko)",
              borderColor: "var(--color-hanko)",
              background: "rgba(176, 47, 47, 0.06)",
            }}
            title={`This stage needs at least one downloaded provider for: ${missing.join(", ")}`}
          >
            <span className="text-[12px] leading-none">⚠</span>
            missing: {missing.join(", ")}
          </span>
        )}
      </header>

      <div className="flex flex-col">
        {providers.map((p, i) => (
          <ProviderRow
            key={p.name}
            provider={p}
            first={i === 0}
            stageColor={stage.hex}
            bundle={bundleFor(p, allModels)}
            onLoad={onLoad}
            onDownload={onDownload}
            onCancel={onCancel}
            onDelete={onDelete}
            loading={loadingName === p.name}
            busyDownload={busyDownload}
            busyCancel={busyCancel}
            busyDelete={busyDelete}
          />
        ))}
      </div>
    </section>
  );
}

interface ProviderRowProps {
  provider: ProviderInfo;
  bundle: ModelBundle;
  first?: boolean;
  stageColor: string;
  onLoad: (p: ProviderInfo) => void;
  onDownload: (modelIds: string[]) => void;
  onCancel: (modelIds: string[]) => void;
  onDelete: (modelIds: string[]) => void;
  loading: boolean;
  busyDownload: boolean;
  busyCancel: boolean;
  busyDelete: boolean;
}

function ProviderRow({
  provider, bundle, first, stageColor,
  onLoad, onDownload, onCancel, onDelete,
  loading, busyDownload, busyCancel, busyDelete,
}: ProviderRowProps) {
  const totalSize = bundle.models.reduce((sum, m) => sum + (extractSize(m) ?? 0), 0)
    || provider.sizeBytes
    || 0;
  const isLoaded = provider.status === "ready";
  return (
    <div
      className={`grid items-center gap-4 py-3 px-1 ${first ? "" : "border-t border-ink-3/[0.07]"}`}
      style={{ gridTemplateColumns: "auto 1fr auto auto auto" }}
    >
      <span
        className="w-4 h-4 rounded-full flex items-center justify-center"
        style={{
          border: `1.5px solid ${stageColor}`,
          background: isLoaded ? stageColor : "transparent",
        }}
        aria-label={isLoaded ? "loaded" : "not loaded"}
      >
        {isLoaded && <span className="text-page font-bold text-[9px]">✓</span>}
      </span>
      <div>
        <div className="flex items-baseline gap-2">
          <span className="font-serif text-[14px] font-medium">{provider.name}</span>
          <span className="font-serif italic text-[11px] text-ink-3">
            [{provider.resourceType}]
            {provider.role !== "primary" && ` · ${provider.role}`}
          </span>
        </div>
        {provider.description && (
          <div className="font-serif italic text-[12px] text-ink-3 mt-0.5">{provider.description}</div>
        )}
      </div>
      <span className="font-serif text-[11px] text-ink-3 min-w-[60px] text-right">
        {totalSize > 0 ? humanSize(totalSize) : "—"}
      </span>
      <RowStatus provider={provider} bundle={bundle} />
      <RowActions
        provider={provider}
        bundle={bundle}
        loading={loading}
        busyDownload={busyDownload}
        busyCancel={busyCancel}
        busyDelete={busyDelete}
        onLoad={onLoad}
        onDownload={onDownload}
        onCancel={onCancel}
        onDelete={onDelete}
      />
    </div>
  );
}

function RowStatus({ provider, bundle }: { provider: ProviderInfo; bundle: ModelBundle }) {
  if (bundle.status === "downloading") {
    return (
      <div className="flex items-center gap-2 min-w-[130px]">
        <span className="relative h-1 w-20 bg-rule-soft rounded-full">
          <span
            className="absolute inset-y-0 left-0 bg-ink-2 rounded-full"
            style={{ width: `${(bundle.progress ?? 0) * 100}%` }}
          />
        </span>
        <span className="font-serif italic text-[11px] text-ink-3">
          {Math.round((bundle.progress ?? 0) * 100)}%
        </span>
      </div>
    );
  }
  let color = "var(--color-ink-3)";
  let label = "not downloaded";
  if (bundle.status === "none") {
    // Cloud APIs and any provider with no backing models: drive purely
    // from the provider's load state.
    if (provider.status === "ready") { color = "var(--color-status-ok)"; label = "loaded"; }
    else if (provider.status === "loading") { color = "var(--color-status-warn)"; label = "loading"; }
    else if (provider.status === "error") { color = "var(--color-hanko)"; label = "error"; }
    else { color = "var(--color-ink-3)"; label = "not loaded"; }
  } else if (bundle.status === "missing") {
    label = "not downloaded";
  } else if (bundle.status === "ready") {
    if (provider.status === "ready") { color = "var(--color-status-ok)"; label = "loaded"; }
    else if (provider.status === "loading") { color = "var(--color-status-warn)"; label = "loading"; }
    else if (provider.status === "error") { color = "var(--color-hanko)"; label = "error"; }
    else { color = "var(--color-ink-2)"; label = "downloaded"; }
  }
  return (
    <span
      className="inline-flex items-center gap-1.5 font-serif italic text-[11px] min-w-[130px]"
      style={{ color }}
    >
      <span className="w-1.5 h-1.5 rounded-full" style={{ background: color }} />
      {label}
    </span>
  );
}

function RowActions({
  provider, bundle,
  loading, busyDownload, busyCancel, busyDelete,
  onLoad, onDownload, onCancel, onDelete,
}: {
  provider: ProviderInfo;
  bundle: ModelBundle;
  loading: boolean;
  busyDownload: boolean;
  busyCancel: boolean;
  busyDelete: boolean;
  onLoad: (p: ProviderInfo) => void;
  onDownload: (modelIds: string[]) => void;
  onCancel: (modelIds: string[]) => void;
  onDelete: (modelIds: string[]) => void;
}) {
  const ids = bundle.models.map((m) => m.id);
  const isLoaded = provider.status === "ready";
  const isLoading = loading || provider.status === "loading";

  // Cloud APIs / providers with no backing models: load button, no trash.
  if (bundle.status === "none") {
    if (isLoaded) return <span className="font-serif italic text-[11px] text-ink-3 px-2">loaded</span>;
    if (isLoading) return <InkButton variant="ghost" small disabled>loading…</InkButton>;
    return (
      <InkButton variant="ghost" small disabled={loading} onClick={() => onLoad(provider)}>
        load
      </InkButton>
    );
  }

  // Delete every file in the bundle. For multi-file repos (e.g. manga-ocr
  // ONNX bundle) the server's uncache() handles wiping the whole repo dir,
  // so a single call per registered model id is enough to take the bundle
  // back to "not downloaded". Allowed even when the provider is loaded —
  // the file disappears from disk but the in-memory weights keep working
  // until next load.
  const canDelete = bundle.models.some((m) => m.status === "ready");
  const trash = (
    <button
      type="button"
      aria-label="Delete local model files"
      title={isLoaded
        ? "Delete local model files (in-memory weights are unaffected)"
        : "Delete local model files"}
      disabled={!canDelete || busyDelete || bundle.status === "downloading"}
      onClick={() => onDelete(ids)}
      className="w-[26px] h-[26px] inline-flex items-center justify-center rounded-[3px] border border-ink-3/30 bg-transparent text-ink-3 hover:text-hanko hover:border-hanko/60 disabled:opacity-30 disabled:cursor-not-allowed cursor-pointer"
    >
      <TrashIcon />
    </button>
  );

  let primary: React.ReactNode = null;
  if (bundle.status === "downloading") {
    primary = (
      <InkButton variant="ghost" small disabled={busyCancel} onClick={() => onCancel(ids)}>
        {busyCancel ? "cancelling…" : "cancel"}
      </InkButton>
    );
  } else if (bundle.status === "missing") {
    const missingIds = bundle.models.filter((m) => m.status !== "ready").map((m) => m.id);
    primary = (
      <InkButton variant="primary" small disabled={busyDownload} onClick={() => onDownload(missingIds)}>
        {busyDownload ? "starting…" : "download"}
      </InkButton>
    );
  } else if (bundle.status === "ready") {
    if (isLoaded) {
      // Nothing to do; status chip already says "loaded".
      primary = null;
    } else if (isLoading) {
      primary = <InkButton variant="ghost" small disabled>loading…</InkButton>;
    } else {
      primary = (
        <InkButton variant="primary" small disabled={loading} onClick={() => onLoad(provider)}>
          load
        </InkButton>
      );
    }
  }

  return (
    <div className="flex items-center gap-1.5">
      {primary}
      {trash}
    </div>
  );
}

function TrashIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden>
      <path
        d="M2.5 4h11M6 4V2.5h4V4M4 4l.7 9.2A1.3 1.3 0 0 0 6 14.4h4a1.3 1.3 0 0 0 1.3-1.2L12 4"
        stroke="currentColor"
        strokeWidth="1.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function extractSize(m: ModelInfo): number | null {
  return (m as ModelInfo & { sizeBytes?: number }).sizeBytes ?? null;
}

function humanSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(0)} MB`;
  return `${(bytes / 1024 / 1024 / 1024).toFixed(1)} GB`;
}
