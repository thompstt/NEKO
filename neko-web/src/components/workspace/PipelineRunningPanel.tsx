/**
 * PipelineRunningPanel — top half of the workspace right rail.
 *
 * Always visible (replaces the old hanko-stamps header). Shows the five
 * pipeline stages as a vertical list; each row is clickable to run that
 * stage (when nothing else is running). A "run all" button in the header
 * fires the full pipeline.
 *
 * When a run is in flight, the row for the active stage shows a progress
 * bar + per-region ticker, and the footer swaps in a cancel button.
 */

import { STAGE_DEFS } from "../../util/stageDef";
import type { PipelineStage } from "../../api/types";
import type { StageProgress } from "../../stores/pipelineStore";
import SectionLabel from "../shared/SectionLabel";
import InkButton from "../shared/InkButton";

interface Props {
  completedStages: PipelineStage[];
  runningStage: PipelineStage | null;
  loadingModel: string | null;
  /** running-stage progress (from `event_bus`); null if not yet known. */
  stageProgress: StageProgress | null;
  /** Per-region tick rows from the event stream. */
  regions: Array<{
    n: number;
    ja: string;
    state: "queued" | "running" | "done";
    ms?: number;
  }>;
  /** Resource utilization for the footer (only shown while running). */
  gpu?: string;
  memory?: string;
  onStageClick: (stage: PipelineStage) => void;
  onRunAll: () => void;
  onCancel: () => void;
  onReset: () => void;
  /** False while a stage is running — reset is disabled to avoid SSE races. */
  canReset: boolean;
}

export default function PipelineRunningPanel({
  completedStages, runningStage, loadingModel,
  stageProgress, regions, gpu, memory,
  onStageClick, onRunAll, onCancel, onReset, canReset,
}: Props) {
  const isRunning = runningStage != null;
  const stageOrderIdx = runningStage ? STAGE_DEFS.findIndex((s) => s.id === runningStage) : -1;
  const summary = isRunning
    ? `Stage ${stageOrderIdx + 1} of 5 · ${runningStage}${loadingModel ? ` · loading ${loadingModel}` : ""}`
    : completedStages.length === STAGE_DEFS.length
      ? "all stages complete"
      : `${completedStages.length} of 5 complete · ready`;

  return (
    <div className="flex flex-col min-h-0 border-b border-ink-3/20">
      <div className="px-[22px] pt-4 pb-3 border-b border-ink-3/15 shrink-0">
        <div className="flex items-baseline justify-between gap-3">
          <div className="font-serif text-[17px] font-semibold">Run progress</div>
          {isRunning ? (
            <SectionLabel>live</SectionLabel>
          ) : (
            <button
              type="button"
              onClick={onRunAll}
              className="font-serif italic text-[12px] text-hanko-dk hover:text-hanko bg-transparent border border-hanko/40 hover:border-hanko rounded-[2px] px-2.5 py-1 cursor-pointer"
              aria-label="run all stages"
            >
              ▶ run all
            </button>
          )}
        </div>
        <div className="font-serif italic text-ink-3 text-[12px] mt-1">{summary}</div>
      </div>

      <div className="overflow-y-auto px-[22px] py-2 max-h-[40vh]">
        {STAGE_DEFS.map((s) => {
          const done = completedStages.includes(s.id);
          const running = s.id === runningStage;
          const state = running ? "running" : done ? "done" : "queued";
          const disabled = isRunning;
          const matchesProgress = stageProgress?.stage === s.id;
          const fraction = matchesProgress ? stageProgress!.fraction : 0;
          const message = matchesProgress ? stageProgress!.message : null;
          return (
            <StageRow
              key={s.id}
              stage={s}
              state={state}
              progress={fraction}
              message={message}
              disabled={disabled}
              onClick={() => onStageClick(s.id)}
            />
          );
        })}

        {isRunning && regions.length > 0 && (
          <>
            <SectionLabel className="block mt-[18px] mb-2.5">per region</SectionLabel>
            {regions.map((r) => (
              <RegionTicker key={r.n} {...r} />
            ))}
          </>
        )}
      </div>

      <div className="px-[22px] py-2.5 border-t border-ink-3/15 flex justify-between items-center shrink-0">
        <span className="font-serif italic text-[12px] text-ink-3">
          {isRunning ? `${gpu ? `GPU ${gpu}` : ""}${gpu && memory ? " · " : ""}${memory ?? ""}` : ""}
        </span>
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onReset}
            disabled={!canReset}
            title={canReset ? undefined : "Cancel the run first"}
            className="bg-transparent border-0 font-serif italic text-[12px] text-hanko-dk hover:text-hanko cursor-pointer disabled:text-ink-3/40 disabled:cursor-not-allowed"
          >
            Reset this page…
          </button>
          {isRunning && <InkButton variant="ghost" small onClick={onCancel}>cancel run</InkButton>}
        </div>
      </div>
    </div>
  );
}

function StageRow({
  stage, state, progress, message, disabled, onClick,
}: {
  stage: typeof STAGE_DEFS[number];
  state: "queued" | "running" | "done";
  progress: number;
  message: string | null;
  disabled: boolean;
  onClick: () => void;
}) {
  const filled = state !== "queued";
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="group w-full flex items-center gap-3 py-2 border-b border-ink-3/15 last:border-b-0 text-left cursor-pointer disabled:cursor-default disabled:hover:bg-transparent hover:bg-cream/60 -mx-[6px] px-[6px] rounded-[2px]"
      aria-label={`${state === "done" ? "rerun" : "run"} ${stage.label}`}
    >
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
          <>
            <div className="mt-1.5 h-[3px] bg-rule-soft rounded-full relative overflow-hidden">
              <span className="absolute inset-y-0 left-0 rounded-full" style={{ width: `${progress * 100}%`, background: stage.hex }} />
            </div>
            {message && (
              <div className="mt-1 font-serif italic text-[11px] text-ink-3 truncate">
                {message}
              </div>
            )}
          </>
        )}
      </div>
      <span className="font-serif italic text-[11px] text-ink-3">
        {state === "done" ? "✓" : state === "running" ? "···" : "—"}
      </span>
    </button>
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
