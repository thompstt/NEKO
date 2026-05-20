/**
 * PipelineRunningPanel — replaces the right rail while `run-all` is in flight.
 * Top: aggregate "Stage 2 of 5 · ocr · …" summary + per-stage progress rows.
 * Bottom: per-region ticker (one line per region with current state + ms).
 *
 * Wires up to the existing pipeline store + SSE event stream.
 */

import { STAGE_DEFS } from "../../util/stageDef";
import type { PipelineStage } from "../../api/types";
import SectionLabel from "../shared/SectionLabel";
import InkButton from "../shared/InkButton";

interface Props {
  completedStages: PipelineStage[];
  runningStage: PipelineStage | null;
  loadingModel: string | null;
  /** running-stage progress 0..1 (from `event_bus`); null if not yet known. */
  stageProgress: number | null;
  /** Per-region tick rows from the event stream. */
  regions: Array<{
    n: number;
    ja: string;
    state: "queued" | "running" | "done";
    ms?: number;
  }>;
  /** Resource utilization for the bottom-left strip. */
  gpu: string;   // "1/1"
  memory: string; // "2.1G"
  onCancel: () => void;
}

export default function PipelineRunningPanel({
  completedStages, runningStage, loadingModel,
  stageProgress, regions, gpu, memory, onCancel,
}: Props) {
  const stageOrderIdx = runningStage ? STAGE_DEFS.findIndex((s) => s.id === runningStage) : 0;
  return (
    <div className="flex flex-col flex-1 min-h-0">
      <div className="px-[22px] pt-4 pb-3 border-b border-ink-3/15 shrink-0">
        <div className="flex items-baseline justify-between">
          <div className="font-serif text-[17px] font-semibold">Run progress</div>
          <SectionLabel>live</SectionLabel>
        </div>
        <div className="font-serif italic text-ink-3 text-[12px] mt-1">
          Stage {stageOrderIdx + 1} of 5 · {runningStage ?? "—"}
          {loadingModel ? ` · loading ${loadingModel}` : ""}
        </div>
      </div>

      <div className="overflow-y-auto flex-1 px-[22px] py-3.5">
        {STAGE_DEFS.map((s) => {
          const done = completedStages.includes(s.id);
          const running = s.id === runningStage;
          const state = done ? "done" : running ? "running" : "queued";
          return (
            <StageRow key={s.id} stage={s} state={state} progress={running ? stageProgress ?? 0 : 0} />
          );
        })}

        <SectionLabel className="block mt-[18px] mb-2.5">per region</SectionLabel>
        {regions.map((r) => (
          <RegionTicker key={r.n} {...r} />
        ))}
      </div>

      <div className="px-[22px] py-2.5 border-t border-ink-3/15 flex justify-between items-center shrink-0">
        <span className="font-serif italic text-[12px] text-ink-3">GPU {gpu} · {memory}</span>
        <InkButton variant="ghost" small onClick={onCancel}>cancel run</InkButton>
      </div>
    </div>
  );
}

function StageRow({ stage, state, progress }: { stage: typeof STAGE_DEFS[number]; state: "queued" | "running" | "done"; progress: number }) {
  const filled = state !== "queued";
  return (
    <div className="flex items-center gap-3 py-2 border-b border-ink-3/15">
      <span
        className={`flex items-center justify-center font-serif-ja font-bold ${state === "running" ? "animate-pulse-soft" : ""}`}
        style={{
          width: 28, height: 28, borderRadius: 3,
          background: filled ? stage.hex : "transparent",
          border: `1.5px solid ${stage.hex}`,
          color: filled ? "var(--color-page)" : "var(--color-ink-3)",
          opacity: state === "queued" ? 0.4 : 1,
          fontSize: 15,
        }}
      >{stage.kanji}</span>
      <div className="flex-1 min-w-0">
        <div className={`font-serif text-[13px] ${state === "queued" ? "text-ink-3" : "text-ink"}`}>{stage.label}</div>
        {state === "running" && (
          <div className="mt-1.5 h-[3px] bg-rule-soft rounded-full relative overflow-hidden">
            <span className="absolute inset-y-0 left-0 rounded-full" style={{ width: `${progress * 100}%`, background: stage.hex }} />
          </div>
        )}
      </div>
      <span className="font-serif italic text-[11px] text-ink-3">
        {state === "done" ? "✓" : state === "running" ? "···" : "—"}
      </span>
    </div>
  );
}

function RegionTicker({ n, ja, state, ms }: { n: number; ja: string; state: "queued" | "running" | "done"; ms?: number }) {
  const running = state === "running";
  const done = state === "done";
  return (
    <div
      className="grid items-center py-1 gap-2.5"
      style={{ gridTemplateColumns: "20px 1fr auto", opacity: state === "queued" ? 0.5 : 1 }}
    >
      <span className="font-serif italic text-[11px] text-ink-3">{n}.</span>
      <span className={`font-serif-ja text-[13px] truncate ${done ? "text-ink-2" : "text-ink"}`}>{ja}</span>
      <span className="font-mono text-[10px] text-ink-3 flex items-center gap-1">
        {running && <span className="w-1.5 h-1.5 rounded-full bg-stage-ocr animate-pulse-soft" />}
        {done ? `${ms ?? 0}ms` : running ? "···" : "—"}
      </span>
    </div>
  );
}
