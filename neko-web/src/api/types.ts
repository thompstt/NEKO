// --- Enums ---
export type PipelineStage = "detect" | "ocr" | "translate" | "inpaint" | "render";
export type RegionType = "bubble" | "caption" | "sfx";
export type BlockType = "text" | "picture" | "ruler" | "barcode";
export type ProviderStatus = "not_loaded" | "loading" | "ready" | "error";
export type ResourceType = "gpu" | "cpu" | "network";

export const PIPELINE_STAGES: PipelineStage[] = [
  "detect", "ocr", "translate", "inpaint", "render",
];

export const STAGE_DEPENDENCIES: Record<PipelineStage, PipelineStage | null> = {
  detect: null,
  ocr: "detect",
  translate: "ocr",
  inpaint: "detect",
  render: "translate",
};

// --- Core models ---
export interface FontHints {
  textColor: [number, number, number];
  strokeColor: [number, number, number];
  strokeWidth: number;
  fontSize: number;
  lineSpacing: number;
  direction: string;
  angle: number;
  fontFamily?: string;
}

export type RoutingStage = "ocr" | "translate" | "inpaint";
export type RegionRouting = Partial<Record<RoutingStage, boolean>>;

export interface TextRegion {
  boundingBox: [number, number, number, number];
  contourPoints: [number, number][];
  regionType: RegionType;
  blockType: BlockType;
  confidence: number;
  fontHints: FontHints | null;
  // Partial per-region routing override. Missing key falls back to type defaults.
  routing?: RegionRouting | null;
  routingOverrides?: RegionRouting;
}

export interface RecognizedText {
  region: TextRegion;
  text: string;
  confidence: number;
}

export interface TranslatedText {
  original: RecognizedText;
  translatedText: string;
}

// --- API responses ---
export interface HealthResponse {
  status: string;
  version: string;
}

export interface PageUploadResponse {
  pageId: string;
  createdAt: string;
}

export interface GalleryInfo {
  galleryId: number;
  title: string;
  titleJapanese: string | null;
  language: string | null;
  pageCount: number;
}

export interface PageDetailResponse {
  pageId: string;
  createdAt: string;
  completedStages: string[];
}

export interface PageSaveResponse {
  path: string;
}

export interface DetectionResponse {
  regions: TextRegion[];
}

export interface OcrResponse {
  texts: RecognizedText[];
}

export interface GlossaryEntry {
  id: string;
  term: string;
  gloss: string;
  note?: string;
  sourceLang?: "ja";
  targetLang?: "en";
}

export interface TranslationAlternate {
  text: string;
  source: string;
  score: number;
}

export interface StageProgressEvent {
  type: "stage_progress";
  pageId: string;
  stage: PipelineStage;
  progress: number;
  current?: number;
  total?: number;
  detail?: string;
}

export interface TranslationResponse {
  translations: TranslatedText[];
  // Compatibility alias used by some UI components.
  texts?: TranslatedText[];
}

export type TranslateResponse = TranslationResponse;

export interface ArtifactResponse {
  artifactUrl: string;
}

export interface RunAllResponse {
  completedStages: string[];
}

export interface RunBatchResponse {
  results: Record<string, { completedStages?: string[]; error?: string }>;
}

export interface StageLoadingResponse {
  status: "loading";
  model: string;
}

export type StageResult<T> =
  | { loading: false; data: T }
  | { loading: true; model: string };

export interface ConfigResponse {
  activeProviders: Record<string, string>;
  host: string;
  port: number;
  ocrRegionTypes: string[];
  translateRegionTypes: string[];
  inpaintRegionTypes: string[];
  // Optional surfaces consumed by the Reader's Desk settings UI.
  // The server doesn't return these today; the UI uses sensible fallbacks.
  baseUrl?: string;
  version?: string;
  gpuConcurrency?: number;
  cpuConcurrency?: number;
  networkConcurrency?: number;
  modelCacheDir?: string;
  sessionsDir?: string;
  routingDefaults?: Partial<Record<RoutingStage, RegionType[]>>;
  // Detection tuning knobs surfaced by DetectionTuningPanel.
  detectionThreshold?: number;
  detectionMinSize?: number;
  detectionMaskDilation?: number;
}

export interface ProviderInfo {
  name: string;
  stage: PipelineStage;
  role: string;
  resourceType: ResourceType;
  status: ProviderStatus;
  loadProgress: number | null;
  description?: string;
  sizeBytes?: number;
  /** ModelRegistry IDs this provider depends on. Empty for cloud APIs. */
  modelIds: string[];
}

export interface ModelInfo {
  id: string;
  repoId: string;
  filename: string;
  stage: string;
  builtin: boolean;
  status: string;
  downloadProgress: number | null;
  extraFiles: string[];
}

export interface AddModelRequest {
  repoId: string;
  filename: string;
  stage: string;
}

export interface SecretsResponse {
  deeplApiKey: boolean;
  googleApiKey: boolean;
}

export interface SecretsUpdate {
  deeplApiKey?: string;
  googleApiKey?: string;
}

// --- SSE events ---
export type ServerEvent =
  | { type: "model_loading"; stage: string; provider: string }
  | { type: "model_loaded"; stage: string; provider: string }
  | { type: "model_load_error"; stage: string; provider: string; error: string }
  | { type: "stage_progress"; stage: string; pageId: string; runId: string; progress: number; message: string }
  | { type: "stage_started"; pageId: string; stage: string }
  | { type: "stage_completed"; pageId: string; stage: string }
  | { type: "stage_error"; pageId: string; stage: string; error: string }
  | { type: "model_download_progress"; modelId: string; progress: number }
  | { type: "model_download_complete"; modelId: string }
  | { type: "model_download_cancelled"; modelId: string }
  | { type: "model_download_error"; modelId: string; error: string }
  | { type: "run_cancelled"; pageId: string; runId: string; executed: string[] }
  | { type: "library_changed" };

export interface TextOverride {
  regionIndex: number;
  text?: string;
  fontFamily?: string;
  fontSize?: number;
  fontWeight?: string;
  fontColor?: string;
  strokeColor?: string;
  strokeWidth?: number;
  alignment?: "left" | "center" | "right";
  lineSpacing?: number;
  offsetX?: number;
  offsetY?: number;
}

export interface PageEdits {
  textOverrides: TextOverride[];
  layerVisibility: Record<string, boolean>;
}

export interface FontInfo {
  family: string;
  filename: string;
}

// ── Server-side library ─────────────────────────────────────────────────

export interface ChapterPageEntry {
  pageId: string;
  galleryIndex?: number | null;
}

export interface SeriesRecord {
  id: string;
  name: string;
  author?: string | null;
  notes?: string | null;
  sourceLanguage: string;
  targetLanguage: string;
  createdAt: string;
  updatedAt: string;
}

export interface ChapterRecord {
  id: string;
  seriesId: string;
  number: number;
  title?: string | null;
  pages: ChapterPageEntry[];
  createdAt: string;
  updatedAt: string;
}

export interface LibraryTree {
  series: SeriesRecord[];
  chapters: ChapterRecord[];
}
