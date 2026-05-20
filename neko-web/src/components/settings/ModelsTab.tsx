/**
 * ModelsTab — per-stage card listing each provider, with download / activate
 * / cancel actions. Mirrors the data shape of `api.listProviders()` and uses
 * the model registry for download progress.
 */

import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { STAGE_DEFS } from "../../util/stageDef";
import type { ProviderInfo, PipelineStage } from "../../api/types";
import SectionLabel from "../shared/SectionLabel";
import InkButton from "../shared/InkButton";
import HankoStamp from "../shared/HankoStamp";

export default function ModelsTab() {
  const { data: providers = [] } = useQuery({ queryKey: ["providers"], queryFn: api.listProviders });
  const { data: cfg } = useQuery({ queryKey: ["config"], queryFn: api.getConfig });

  const byStage: Record<PipelineStage, ProviderInfo[]> = STAGE_DEFS.reduce(
    (acc, s) => ({ ...acc, [s.id]: providers.filter((p) => p.stage === s.id && p.role === "primary") }),
    {} as Record<PipelineStage, ProviderInfo[]>,
  );
  const auxByStage: Record<PipelineStage, ProviderInfo[]> = STAGE_DEFS.reduce(
    (acc, s) => ({ ...acc, [s.id]: providers.filter((p) => p.stage === s.id && p.role !== "primary") }),
    {} as Record<PipelineStage, ProviderInfo[]>,
  );

  return (
    <div className="max-w-[800px]">
      {STAGE_DEFS.map((s) => (
        <StageCard
          key={s.id}
          stage={s}
          active={cfg?.activeProviders?.[s.id] ?? "—"}
          models={byStage[s.id] ?? []}
          aux={auxByStage[s.id] ?? []}
        />
      ))}
    </div>
  );
}

function StageCard({ stage, active, models, aux }: {
  stage: typeof STAGE_DEFS[number];
  active: string;
  models: ProviderInfo[];
  aux: ProviderInfo[];
}) {
  return (
    <section className="bg-cream rounded-[3px] px-6 py-5 mb-5 border border-ink-3/15 shadow-[0_1px_0_rgba(255,255,255,0.5)_inset,0_1px_2px_rgba(60,40,20,0.06)]">
      <header className="flex items-center gap-3.5 mb-4 pb-3 border-b border-ink-3/15">
        <HankoStamp glyph={stage.kanji} color={stage.hex} size={38} />
        <div className="flex-1">
          <div className="font-serif text-[18px] font-semibold">
            {stage.label}{" "}
            <span className="italic text-ink-3 text-[13px] ml-2">· active: {active}</span>
          </div>
          <div className="font-serif italic text-[11px] text-ink-3 mt-0.5">
            {models.length} provider{models.length === 1 ? "" : "s"}
            {aux.length > 0 && ` · ${aux.length} auxiliary`}
          </div>
        </div>
      </header>

      <div className="flex flex-col">
        {models.map((m, i) => <ModelRow key={m.name} provider={m} active={m.name === active} stageColor={stage.hex} first={i === 0} />)}
      </div>
      {aux.length > 0 && (
        <>
          <div className="mt-3.5 mb-2 flex items-center gap-2">
            <SectionLabel>auxiliary</SectionLabel>
            <span className="flex-1 h-px bg-ink-3/15" />
          </div>
          {aux.map((m) => <ModelRow key={m.name} provider={m} active={false} stageColor={stage.hex} aux />)}
        </>
      )}
    </section>
  );
}

function ModelRow({ provider, active, stageColor, first, aux }: {
  provider: ProviderInfo;
  active: boolean;
  stageColor: string;
  first?: boolean;
  aux?: boolean;
}) {
  return (
    <div
      className={`grid items-center gap-4 py-3 px-1 ${first ? "" : "border-t border-ink-3/[0.07]"} ${aux ? "opacity-85" : ""}`}
      style={{ gridTemplateColumns: "auto 1fr auto auto auto" }}
    >
      <span
        className="w-4 h-4 rounded-full flex items-center justify-center relative"
        style={{ border: `1.5px solid ${stageColor}`, background: active ? stageColor : "transparent" }}
      >
        {active && <span className="text-page font-bold text-[9px]">✓</span>}
      </span>
      <div>
        <div className="flex items-baseline gap-2">
          <span className="font-serif text-[14px] font-medium">{provider.name}</span>
          <span className="font-serif italic text-[11px] text-ink-3">[{provider.resourceType}]</span>
        </div>
        {provider.description && (
          <div className="font-serif italic text-[12px] text-ink-3 mt-0.5">{provider.description}</div>
        )}
      </div>
      <span className="font-serif text-[11px] text-ink-3 min-w-[60px] text-right">{provider.sizeBytes ? humanSize(provider.sizeBytes) : "—"}</span>
      <StatusChip status={provider.status} progress={provider.loadProgress ?? undefined} />
      <ProviderAction status={provider.status} active={active} />
    </div>
  );
}

function StatusChip({ status, progress }: { status: ProviderInfo["status"]; progress?: number }) {
  if (status === "loading" && progress != null) {
    return (
      <div className="flex items-center gap-2 min-w-[130px]">
        <span className="relative h-1 w-20 bg-rule-soft rounded-full">
          <span className="absolute inset-y-0 left-0 bg-ink-2 rounded-full" style={{ width: `${progress * 100}%` }} />
        </span>
        <span className="font-serif italic text-[11px] text-ink-3">{Math.round(progress * 100)}%</span>
      </div>
    );
  }
  const map: Record<string, { color: string; label: string }> = {
    ready:      { color: "var(--color-status-ok)",   label: "ready" },
    error:      { color: "var(--color-hanko)",       label: "error" },
    not_loaded: { color: "var(--color-ink-3)",       label: "not loaded" },
    loading:    { color: "var(--color-status-warn)", label: "loading" },
  };
  const m = map[status] ?? { color: "var(--color-ink-3)", label: String(status).toLowerCase() };
  return (
    <span className="inline-flex items-center gap-1.5 font-serif italic text-[11px] min-w-[130px]" style={{ color: m.color }}>
      <span className="w-1.5 h-1.5 rounded-full" style={{ background: m.color }} />
      {m.label}
    </span>
  );
}

function ProviderAction({ status, active }: { status: ProviderInfo["status"]; active: boolean }) {
  if (status === "loading")    return <InkButton variant="ghost" small>cancel</InkButton>;
  if (status === "not_loaded") return <InkButton variant="primary" small>download</InkButton>;
  if (active)                  return <span className="font-serif italic text-[11px] text-ink-3">active</span>;
  return <InkButton variant="ghost" small>activate</InkButton>;
}

function humanSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(0)} MB`;
  return `${(bytes / 1024 / 1024 / 1024).toFixed(1)} GB`;
}
