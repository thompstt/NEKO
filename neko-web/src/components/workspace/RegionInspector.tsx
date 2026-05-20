/**
 * RegionInspector — the deep editor for a single selected region. Replaces
 * the TranscriptPanel in the right rail when a region is "pinned."
 *
 * Sections (top-down): region nav · type · original (ja, editable) · translation
 * (en) + alternates · style (font/size/color/stroke/align/direction) + live
 * preview · per-stage routing (with per-region override markers) · footer
 * actions (delete / revert / save).
 *
 * For brevity, several sub-controls (FontPicker, ColorPair, NumberStep,
 * AlignPicker, StrokePicker) are inlined here. In production, peel them
 * into siblings under `components/workspace/controls/`.
 */

import { useState } from "react";
import type { TextRegion, RecognizedText, TranslatedText, PipelineStage, RoutingStage } from "../../api/types";
import { STAGE_DEFS } from "../../util/stageDef";
import SectionLabel from "../shared/SectionLabel";
import InkButton from "../shared/InkButton";
import { cn } from "../../util/cn";

interface Alternate {
  text: string;
  source: string;
  score: number;
}

interface Props {
  region: TextRegion;
  regionIndex: number;
  total: number;
  ocr?: RecognizedText;
  translation?: TranslatedText;
  /** Alternative translations from competing providers + literal pass. */
  alternates?: Alternate[];
  completedStages: PipelineStage[];
  onPrev: () => void;
  onNext: () => void;
  onClose: () => void;
  onUpdate: (region: TextRegion) => void;
  onUpdateTranslation: (text: string) => void;
  onUpdateOcr: (text: string) => void;
  onReOcr: () => void;
  onReTranslate: () => void;
  onDelete: () => void;
  onSave: () => void;
}

export default function RegionInspector(props: Props) {
  const { region, regionIndex, total, ocr, translation, alternates, completedStages,
          onPrev, onNext, onClose, onUpdate, onUpdateTranslation, onReOcr, onDelete, onSave } = props;
  const [editingOcr, setEditingOcr] = useState(false);

  return (
    <div className="flex flex-col min-h-0 flex-1">
      {/* Header */}
      <header className="px-[22px] pt-3.5 pb-3 border-b border-ink-3/20 shrink-0 bg-gradient-to-b from-hanko-soft to-transparent">
        <div className="flex items-baseline justify-between">
          <div className="flex items-baseline gap-3">
            <SectionLabel>region</SectionLabel>
            <span className="font-serif text-[22px] font-semibold">
              {regionIndex + 1}{" "}
              <span className="italic text-ink-3 text-[13px]">of {total}</span>
            </span>
          </div>
          <div className="flex items-center gap-1">
            <NavArrow onClick={onPrev}>‹</NavArrow>
            <NavArrow onClick={onNext}>›</NavArrow>
            <span className="w-px h-4 bg-ink-3/30 mx-1.5" />
            <button
              onClick={onClose}
              className="bg-transparent border-0 text-ink-3 font-serif text-[14px] cursor-pointer px-2 py-1 hover:text-ink"
            >✕</button>
          </div>
        </div>
        <div className="font-serif italic text-[12px] text-ink-3 mt-1">
          detected at {(region.confidence * 100).toFixed(0)}%
        </div>
      </header>

      <div className="overflow-y-auto flex-1">
        {/* Type */}
        <Block label="Type">
          <SegmentedRow>
            <Seg active={region.regionType === "bubble"} onClick={() => onUpdate({ ...region, regionType: "bubble" })}>○ bubble</Seg>
            <Seg active={region.regionType === "caption"} onClick={() => onUpdate({ ...region, regionType: "caption" })}>□ caption</Seg>
            <Seg active={region.regionType === "sfx"} onClick={() => onUpdate({ ...region, regionType: "sfx" })}>✦ sfx</Seg>
          </SegmentedRow>
        </Block>

        {/* Original */}
        <Block label="Original · ja" right={<Aux>paddleocr-vl · {(region.confidence * 100).toFixed(0)}%</Aux>}>
          {editingOcr ? (
            <textarea
              autoFocus
              defaultValue={ocr?.text ?? ""}
              rows={2}
              onBlur={(e) => { props.onUpdateOcr(e.target.value); setEditingOcr(false); }}
              className="w-full bg-page border border-ink-3/30 rounded-[2px] px-3.5 py-2.5 font-serif-ja text-[17px] text-ink leading-[1.55] outline-none focus:border-hanko"
            />
          ) : (
            <div className="bg-page border border-ink-3/30 rounded-[2px] px-3.5 py-2.5 font-serif-ja text-[17px] text-ink leading-[1.55]">
              {ocr?.text ?? "—"}
            </div>
          )}
          <div className="flex justify-end gap-2.5 mt-2">
            <IconLink onClick={onReOcr}>↻ re-ocr</IconLink>
            <IconLink onClick={() => setEditingOcr(true)}>✎ edit</IconLink>
          </div>
        </Block>

        {/* Translation + alternates */}
        <Block label="Translation · en" right={<Aux>deepl</Aux>}>
          <textarea
            value={translation?.translatedText ?? ""}
            onChange={(e) => onUpdateTranslation(e.target.value)}
            rows={2}
            className="w-full bg-page border-2 border-hanko/30 rounded-[2px] px-3.5 py-2.5 font-serif text-[17px] text-ink leading-[1.4] outline-none focus:border-hanko"
          />
          {alternates && alternates.length > 0 && (
            <div className="mt-2.5">
              <SectionLabel className="block mb-1.5">alternates</SectionLabel>
              {alternates.map((a, i) => (
                <AlternateRow
                  key={i}
                  text={a.text}
                  source={a.source}
                  score={a.score}
                  onUse={() => onUpdateTranslation(a.text)}
                />
              ))}
            </div>
          )}
        </Block>

        {/* Style (uses placeholder controls — production code can replace these with
            the existing TextStylePanel implementation). */}
        <Block label="Style">
          {/* See HANDOFF.md "Style controls" for the controls to plug in here. */}
          <div className="grid grid-cols-2 gap-2.5 text-[12px]">
            <Field label="font">
              <Cell>{region.fontHints?.fontFamily ?? "Comic Neue"}</Cell>
            </Field>
            <Field label="size">
              <Cell>{region.fontHints?.fontSize ?? 24} pt</Cell>
            </Field>
          </div>
          {/* Live as-rendered preview */}
          <div
            className="mt-3.5 px-4 py-4 rounded-[2px] border border-ink-3/15 text-center text-[22px] leading-[1.15]"
            style={{
              background: "#f6f4ef",
              fontFamily: `"${region.fontHints?.fontFamily ?? "Comic Neue"}", sans-serif`,
              color: "#0a0a0a",
              textShadow: "-1px -1px 0 #fff,1px -1px 0 #fff,-1px 1px 0 #fff,1px 1px 0 #fff",
            }}
          >
            {translation?.translatedText ?? "—"}
            <div className="font-serif italic text-[10px] text-ink-3 mt-2" style={{ textShadow: "none" }}>
              ↑ as rendered
            </div>
          </div>
        </Block>

        {/* Routing */}
        <Block label="Stage routing" right={<Aux>per-region override</Aux>}>
          {STAGE_DEFS.map((s) => {
            const isRoutable = (s.id === "ocr" || s.id === "translate" || s.id === "inpaint");
            const key = isRoutable ? (s.id as RoutingStage) : null;
            const overrides = region.routingOverrides ?? {};
            const overridden = key != null && key in overrides;
            const enabled = key != null ? (overrides[key] ?? true) : true;
            return (
              <RoutingRow
                key={s.id}
                stage={s.id}
                completed={completedStages.includes(s.id)}
                overridden={overridden}
                enabled={enabled}
                onToggle={(v) => {
                  if (key == null) return;
                  onUpdate({
                    ...region,
                    routingOverrides: { ...overrides, [key]: v },
                  });
                }}
              />
            );
          })}
        </Block>
      </div>

      {/* Footer */}
      <footer className="px-[22px] py-3 border-t border-ink-3/20 bg-cream flex items-center justify-between shrink-0">
        <button onClick={onDelete} className="bg-transparent border-0 font-serif italic text-[12px] text-hanko-dk cursor-pointer hover:text-hanko">
          ⌫ delete region
        </button>
        <div className="flex gap-2">
          <InkButton variant="ghost" small>revert</InkButton>
          <InkButton variant="primary" small onClick={onSave}>save</InkButton>
        </div>
      </footer>
    </div>
  );
}

// ----- internal -----
function Block({ label, right, children }: { label: string; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="px-[22px] py-[18px] border-b border-ink-3/15">
      <div className="flex items-baseline justify-between mb-2.5">
        <SectionLabel>{label}</SectionLabel>
        {right}
      </div>
      {children}
    </section>
  );
}
function Aux({ children }: { children: React.ReactNode }) {
  return <span className="font-serif italic text-[11px] text-ink-3">{children}</span>;
}
function NavArrow({ children, onClick }: { children: React.ReactNode; onClick: () => void }) {
  return (
    <button onClick={onClick} className="w-[26px] h-[22px] border border-ink-3/40 bg-page text-ink-2 rounded-[2px] font-serif text-[12px] cursor-pointer hover:border-ink hover:text-ink">
      {children}
    </button>
  );
}
function IconLink(props: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button {...props} className="bg-transparent border-0 text-ink-2 font-serif italic text-[12px] cursor-pointer hover:text-ink p-0" />;
}
function SegmentedRow({ children }: { children: React.ReactNode }) {
  return <div className="inline-flex bg-cream rounded-[2px] border border-ink-3/20 p-0.5 text-[12px]">{children}</div>;
}
function Seg({ active, children, onClick }: { active?: boolean; children: React.ReactNode; onClick?: () => void }) {
  return (
    <button
      onClick={onClick}
      className={cn(
        "border-0 rounded-[1px] font-serif px-3 py-1.5 cursor-pointer",
        active ? "bg-ink text-page not-italic" : "bg-transparent text-ink-2 italic hover:text-ink",
      )}
    >{children}</button>
  );
}
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="font-serif italic text-ink-3 text-[11px] mb-1.5">{label}</div>
      {children}
    </div>
  );
}
function Cell({ children }: { children: React.ReactNode }) {
  return <div className="bg-page border border-ink-3/30 rounded-[2px] px-3 py-1.5 text-ink font-serif text-[13px]">{children}</div>;
}

function AlternateRow({ text, source, score, onUse }: { text: string; source: string; score: number; onUse: () => void }) {
  return (
    <div className="flex items-center gap-2.5 px-2.5 py-2 bg-page border border-ink-3/20 rounded-[2px] mb-1 cursor-pointer hover:border-hanko">
      <span className="font-serif text-[14px] text-ink flex-1">{text}</span>
      <span className="font-serif italic text-[11px] text-ink-3">{source}</span>
      <span className="font-mono text-[11px] text-ink-3 min-w-[30px]">{score.toFixed(2)}</span>
      <button onClick={onUse} className="bg-transparent border-0 font-serif italic text-[12px] text-ink-2 hover:text-ink cursor-pointer">use</button>
    </div>
  );
}

function RoutingRow({
  stage, completed, overridden, enabled, onToggle,
}: {
  stage: PipelineStage;
  completed: boolean;
  overridden: boolean;
  enabled: boolean;
  onToggle: (v: boolean) => void;
}) {
  const s = STAGE_DEFS.find((d) => d.id === stage)!;
  return (
    <div className="grid grid-cols-[auto_80px_1fr_auto] gap-2.5 items-center py-2 border-b border-ink-3/15">
      <button
        onClick={() => onToggle(!enabled)}
        className="w-[22px] h-[22px] rounded-[3px] flex items-center justify-center font-serif-ja font-bold text-[12px] cursor-pointer"
        style={{
          background: enabled ? s.hex : "transparent",
          border: `1.5px solid ${s.hex}`,
          color: enabled ? "var(--color-page)" : "var(--color-ink-3)",
        }}
      >{s.kanji}</button>
      <span className="font-serif text-[13px] text-ink">{stage}</span>
      <span className="font-serif italic text-[11px] text-ink-3">
        {completed ? "completed" : enabled ? "queued" : "skipped"}
      </span>
      <span
        className="font-serif italic text-[11px]"
        style={{ color: overridden ? "var(--color-hanko)" : "var(--color-ink-2)" }}
      >
        {enabled ? (overridden ? "on · override" : "on") : "off · override"}
      </span>
    </div>
  );
}
