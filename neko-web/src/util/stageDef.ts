/**
 * Single source of truth for the five pipeline stages — their identifier,
 * dependency, vermillion accent, kanji hanko glyph, and human label.
 *
 * Used by:
 *   - PipelineStamps      (header)
 *   - ProgressDots         (per-page status indicator)
 *   - PipelineRunningPanel
 *   - LayerPanel (legacy)
 *   - StageDetailPopover
 *   - ModelsTab
 *
 * If a stage is ever added or renamed, update only this file.
 */

import type { PipelineStage } from "../api/types";

export interface StageDefinition {
  /** Pipeline stage identifier — matches `core/enums.py:PipelineStage`. */
  id: PipelineStage;
  /** Human-readable label (lower-case — preserves the codebase's lowercase-stage convention). */
  label: string;
  /** Single kanji used on hanko stamps throughout the UI. */
  kanji: string;
  /** Tailwind text-color class for accents (`text-stage-detect` etc.). */
  textClass: string;
  /** Tailwind bg-color class. */
  bgClass: string;
  /** Tailwind border-color class. */
  borderClass: string;
  /** Raw hex (for inline-style fallbacks like SVG strokes). */
  hex: string;
}

export const STAGE_DEFS: readonly StageDefinition[] = [
  { id: "detect",    label: "detect",    kanji: "検", textClass: "text-stage-detect",    bgClass: "bg-stage-detect",    borderClass: "border-stage-detect",    hex: "#7d4cc6" },
  { id: "ocr",       label: "ocr",       kanji: "読", textClass: "text-stage-ocr",       bgClass: "bg-stage-ocr",       borderClass: "border-stage-ocr",       hex: "#1b6fa8" },
  { id: "translate", label: "translate", kanji: "訳", textClass: "text-stage-translate", bgClass: "bg-stage-translate", borderClass: "border-stage-translate", hex: "#1f8a5a" },
  { id: "inpaint",   label: "inpaint",   kanji: "消", textClass: "text-stage-inpaint",   bgClass: "bg-stage-inpaint",   borderClass: "border-stage-inpaint",   hex: "#b56a17" },
  { id: "render",    label: "render",    kanji: "刷", textClass: "text-stage-render",    bgClass: "bg-stage-render",    borderClass: "border-stage-render",    hex: "#b2243a" },
] as const;

export const STAGE_BY_ID: Record<PipelineStage, StageDefinition> =
  Object.fromEntries(STAGE_DEFS.map((s) => [s.id, s])) as Record<PipelineStage, StageDefinition>;
