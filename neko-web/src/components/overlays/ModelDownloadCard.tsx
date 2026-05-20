/**
 * ModelDownloadCard — full-overlay card surfacing model download progress.
 * Used both inline (Settings · Models) and as an interruption modal
 * (when a stage is run but the provider isn't loaded).
 *
 * Drives off the existing model-registry SSE events (`download_progress`,
 * `download_complete`). Wire `onCancel` to `api.cancelModelDownload(name)`.
 */

import { STAGE_BY_ID } from "../../util/stageDef";
import HankoStamp from "../shared/HankoStamp";
import SectionLabel from "../shared/SectionLabel";
import InkButton from "../shared/InkButton";
import type { PipelineStage } from "../../api/types";

interface ModelFile {
  name: string;
  sizeBytes: number;
  progress: number;  // 0..1
  pending?: boolean;
}

interface Props {
  stage: PipelineStage;
  modelName: string;
  totalBytes: number;
  downloadedBytes: number;
  files: ModelFile[];
  etaSeconds: number;
  modal?: boolean;        // dim the page behind
  onCancel: () => void;
  onClose?: () => void;
  onViewInSettings?: () => void;
}

export default function ModelDownloadCard(props: Props) {
  const s = STAGE_BY_ID[props.stage];
  const pct = props.totalBytes ? props.downloadedBytes / props.totalBytes : 0;

  const card = (
    <div className="w-[460px] bg-page rounded-[3px] shadow-modal border border-ink-3/20 overflow-hidden">
      <div className="px-5.5 pt-4 pb-3 border-b border-ink-3/15 flex items-center gap-3">
        <HankoStamp glyph={s.kanji} color={s.hex} size={38} />
        <div className="flex-1">
          <div className="font-serif text-[17px] font-semibold">Downloading {props.modelName}</div>
          <div className="font-serif italic text-[12px] text-ink-3 mt-0.5">
            first time loading the {s.label} provider · runs once
          </div>
        </div>
      </div>

      <div className="px-5.5 py-4.5">
        <div className="flex justify-between items-baseline mb-2">
          <span className="font-serif text-[22px] font-semibold">
            <span className="text-hanko">{Math.round(pct * 100)}%</span>
            <span className="font-serif italic text-ink-3 text-[13px] ml-2">
              {humanSize(props.downloadedBytes)} of {humanSize(props.totalBytes)}
            </span>
          </span>
          <span className="font-mono text-[11px] text-ink-3">~{props.etaSeconds}s</span>
        </div>
        <div className="h-2 bg-rule-soft rounded-full overflow-hidden">
          <div
            className="h-full"
            style={{ width: `${pct * 100}%`, background: "linear-gradient(to right, var(--color-ink), var(--color-hanko))" }}
          />
        </div>

        <div className="mt-4.5 pt-3.5" style={{ borderTop: "1px dashed rgba(138,122,102,0.33)" }}>
          <SectionLabel className="block mb-2.5">files</SectionLabel>
          {props.files.map((f) => <FileRow key={f.name} {...f} />)}
        </div>

        <div className="mt-4 px-3 py-2.5 bg-cream rounded-[2px] font-serif italic text-[12px] text-ink-2 flex items-center gap-2.5">
          <span className="text-ink-3">i</span>
          The pipeline will resume automatically when the model is loaded. You can keep editing meanwhile.
        </div>
      </div>

      <div className="px-5.5 py-2.5 border-t border-ink-3/15 bg-cream flex justify-between">
        {props.onViewInSettings && (
          <button onClick={props.onViewInSettings} className="bg-transparent border-0 text-ink-3 font-serif italic text-[12px] cursor-pointer hover:text-ink">
            view in Settings ↗
          </button>
        )}
        <InkButton variant="ghost" small onClick={props.onCancel}>cancel download</InkButton>
      </div>
    </div>
  );

  if (!props.modal) return card;
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center" style={{ background: "rgba(28,22,18,0.32)" }} onClick={props.onClose}>
      <div onClick={(e) => e.stopPropagation()}>{card}</div>
    </div>
  );
}

function FileRow({ name, sizeBytes, progress, pending }: ModelFile) {
  const done = progress >= 1;
  return (
    <div className="grid items-center gap-3 py-1.5 border-b border-ink-3/[0.07] last:border-b-0" style={{ gridTemplateColumns: "1fr auto auto", opacity: pending ? 0.4 : 1 }}>
      <span className="font-mono text-[11px] text-ink">{name}</span>
      <span className="font-serif italic text-[11px] text-ink-3">{humanSize(sizeBytes)}</span>
      <span className="font-serif italic text-[11px] w-[50px] text-right"
        style={{ color: done ? "var(--color-status-ok)" : pending ? "var(--color-ink-3)" : "var(--color-hanko)" }}>
        {done ? "✓ done" : pending ? "pending" : `${Math.round(progress * 100)}%`}
      </span>
    </div>
  );
}

function humanSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`;
}
