import { fromApi, toApi } from "./caseConvert";
import { libraryDb, type GlossaryRow } from "../db/libraryDb";

const DEBUG = localStorage.getItem("neko:debug") === "1";

function debugLog(...args: unknown[]) {
  if (DEBUG) console.debug("[neko:api]", ...args);
}

import type {
  HealthResponse, PageUploadResponse, PageDetailResponse, PageSaveResponse,
  DetectionResponse, OcrResponse, TranslationResponse, ArtifactResponse,
  RunAllResponse, RunBatchResponse, StageResult, ConfigResponse, ProviderInfo, ModelInfo,
  AddModelRequest, SecretsResponse, SecretsUpdate,
  PageEdits, FontInfo, GlossaryEntry, GalleryInfo,
} from "./types";

export class ApiError extends Error {
  constructor(public status: number, public detail: string) {
    super(`${status}: ${detail}`);
    this.name = "ApiError";
  }
}

function getBaseUrl(): string {
  return localStorage.getItem("serverUrl") || "";
}

function authHeaders(): Record<string, string> {
  const token = localStorage.getItem("authToken");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  debugLog(init?.method ?? "GET", path);
  const res = await fetch(`${getBaseUrl()}/api${path}`, {
    ...init,
    headers: { ...authHeaders(), ...init?.headers },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    debugLog(init?.method ?? "GET", path, res.status, body.detail);
    throw new ApiError(res.status, body.detail ?? res.statusText);
  }
  const json = await res.json();
  debugLog(init?.method ?? "GET", path, res.status);
  return fromApi<T>(json);
}

export async function apiJson<T>(path: string, method: string, body?: unknown): Promise<T> {
  return apiFetch<T>(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body != null ? JSON.stringify(toApi(body)) : undefined,
  });
}

export async function apiFetchRaw(path: string, init?: RequestInit): Promise<Response> {
  const res = await fetch(`${getBaseUrl()}/api${path}`, {
    ...init,
    headers: { ...authHeaders(), ...init?.headers },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    throw new ApiError(res.status, body.detail ?? res.statusText);
  }
  return res;
}

async function stageRequest<T>(path: string): Promise<StageResult<T>> {
  debugLog("POST", path);
  const res = await fetch(`${getBaseUrl()}/api${path}`, {
    method: "POST",
    headers: authHeaders(),
  });
  if (res.status === 202) {
    const body = await res.json();
    debugLog("POST", path, "202 loading", body.model);
    return { loading: true, model: body.model };
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    throw new ApiError(res.status, body.detail ?? res.statusText);
  }
  const json = await res.json();
  return { loading: false, data: fromApi<T>(json) };
}

export const api = {
  health: () => apiFetch<HealthResponse>("/health", { method: "GET" }),

  uploadPage: async (file: File): Promise<PageUploadResponse> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${getBaseUrl()}/api/pages`, {
      method: "POST",
      headers: authHeaders(),
      body: form,
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({ detail: res.statusText }));
      throw new ApiError(res.status, body.detail ?? res.statusText);
    }
    return fromApi<PageUploadResponse>(await res.json());
  },

  /** GET /gallery/resolve — resolve a hitomi gallery URL/ID to metadata. */
  resolveGallery: (url: string) =>
    apiFetch<GalleryInfo>(`/gallery/resolve?url=${encodeURIComponent(url)}`, { method: "GET" }),

  /** POST /gallery/pages — download image `index` of `galleryId`, create a page session. */
  createPageFromGallery: (galleryId: number, index: number) =>
    apiJson<PageUploadResponse>("/gallery/pages", "POST", { galleryId, index }),

  listPages: () => apiFetch<PageDetailResponse[]>("/pages", { method: "GET" }),
  getPage: (pageId: string) => apiFetch<PageDetailResponse>(`/pages/${pageId}`, { method: "GET" }),
  deletePage: async (pageId: string): Promise<void> => { await apiFetchRaw(`/pages/${pageId}`, { method: "DELETE" }); },
  savePage: (pageId: string) => apiFetch<PageSaveResponse>(`/pages/${pageId}/save`, { method: "POST" }),
  loadPage: (path: string) => apiJson<PageUploadResponse>("/pages/load", "POST", { path }),
  updateRegions: (pageId: string, regions: unknown[]) => apiJson<{ count: number }>(`/pages/${pageId}/regions`, "PUT", { regions }),
  resetArtifacts: async (pageId: string): Promise<void> => { await apiFetchRaw(`/pages/${pageId}/artifacts`, { method: "DELETE" }); },

  getArtifactBlob: async (pageId: string, stage: string): Promise<Blob> => {
    const res = await apiFetchRaw(`/pages/${pageId}/artifacts/${stage}`);
    return res.blob();
  },
  getArtifactJson: <T>(pageId: string, stage: string) => apiFetch<T>(`/pages/${pageId}/artifacts/${stage}`, { method: "GET" }),
  getMask: async (pageId: string): Promise<Blob> => {
    const res = await apiFetchRaw(`/pages/${pageId}/mask`);
    return res.blob();
  },

  detect: (pageId: string) => stageRequest<DetectionResponse>(`/pages/${pageId}/detect`),
  ocr: (pageId: string) => stageRequest<OcrResponse>(`/pages/${pageId}/ocr`),
  translate: (pageId: string) => stageRequest<TranslationResponse>(`/pages/${pageId}/translate`),
  inpaint: (pageId: string) => stageRequest<ArtifactResponse>(`/pages/${pageId}/inpaint`),
  render: (pageId: string) => stageRequest<ArtifactResponse>(`/pages/${pageId}/render`),
  runAll: (pageId: string) => apiJson<RunAllResponse>(`/pages/${pageId}/run-all`, "POST"),

  runBatch: (pageIds: string[]) =>
    apiJson<RunBatchResponse>("/pages/run-batch", "POST", { pageIds }),

  cancelBatch: async (): Promise<void> => {
    await apiFetchRaw("/pages/cancel-batch", { method: "POST" });
  },

  getConfig: () => apiFetch<ConfigResponse>("/config", { method: "GET" }),
  updateConfig: (activeProviders: Record<string, string>) => apiJson<ConfigResponse>("/config", "PUT", { activeProviders }),
  listProviders: () => apiFetch<ProviderInfo[]>("/config/providers", { method: "GET" }),
  /**
   * Load a specific provider into memory. For primary-role providers this
   * also makes the provider active (unloading any previously-active
   * primary). For aux roles (segmenter, font_detector), just loads — they
   * don't compete for the single active slot.
   */
  loadProvider: (stage: string, name: string) =>
    apiJson<{ status: string; stage: string; provider: string }>(
      `/config/providers/${stage}/${name}/load`, "POST",
    ),

  listModels: () => apiFetch<ModelInfo[]>("/config/models", { method: "GET" }),
  addModel: (req: AddModelRequest) => apiJson<ModelInfo>("/config/models", "POST", req),
  deleteModel: async (modelId: string): Promise<void> => { await apiFetchRaw(`/config/models/${modelId}`, { method: "DELETE" }); },
  downloadModel: (modelId: string) => apiFetch<{ status: string; modelId: string }>(`/config/models/${modelId}/download`, { method: "POST" }),
  cancelDownload: (modelId: string) => apiFetch<{ status: string; modelId: string }>(`/config/models/${modelId}/download/cancel`, { method: "POST" }),
  deleteModelCache: (modelId: string) => apiFetch<{ status: string; modelId: string }>(`/config/models/${modelId}/cache`, { method: "DELETE" }),

  getSecrets: () => apiFetch<SecretsResponse>("/config/secrets", { method: "GET" }),
  updateSecrets: (body: SecretsUpdate) => apiJson<SecretsResponse>("/config/secrets", "PUT", body),

  getEdits: (pageId: string) => apiFetch<PageEdits>(`/pages/${pageId}/edits`, { method: "GET" }),
  patchEdits: (pageId: string, edits: Partial<PageEdits>) => apiJson<PageEdits>(`/pages/${pageId}/edits`, "PATCH", edits),
  listFonts: () => apiFetch<FontInfo[]>("/fonts", { method: "GET" }),

  // ── Reader's Desk additions ─────────────────────────────────────────────
  // The first four expect new neko-server routes. They are stubbed so the UI
  // compiles and runs against the current server; affordances that depend on
  // them degrade gracefully when the route 404s.

  /** GET /pages/{id}/image — the raw upload blob (no artifact stage applied). */
  getOriginalImage: async (pageId: string): Promise<Blob> => {
    const res = await apiFetchRaw(`/pages/${pageId}/image`);
    return res.blob();
  },

  /** GET /pages/{id}/thumbnail — 400px JPEG. */
  getThumbnail: async (pageId: string): Promise<Blob> => {
    const res = await apiFetchRaw(`/pages/${pageId}/thumbnail`);
    return res.blob();
  },

  /** POST /pages/{id}/cancel — abort the in-flight scheduler invocation. */
  cancelRun: async (pageId: string): Promise<void> => {
    await apiFetchRaw(`/pages/${pageId}/cancel`, { method: "POST" });
  },

  // ── client-side fallbacks (no server dependency) ────────────────────────

  /** Mark a page as ready for delivery. Stored in IndexedDB until the server gains a flag. */
  markPageDone: async (pageId: string): Promise<void> => {
    const db = await libraryDb();
    await db.put("pageFlags", { pageId, markedDone: true });
  },

  /** Read the per-page delivery flag. */
  isPageDone: async (pageId: string): Promise<boolean> => {
    const db = await libraryDb();
    const row = await db.get("pageFlags", pageId);
    return !!row?.markedDone;
  },

  /** Glossary CRUD — IndexedDB-backed until the server grows a glossary store. */
  getGlossary: async (): Promise<GlossaryEntry[]> => {
    const db = await libraryDb();
    const rows = await db.getAll("glossary");
    return rows.map((r: GlossaryRow) => ({
      id: r.id,
      term: r.term,
      gloss: r.gloss,
      note: r.note,
      sourceLang: r.sourceLang as "ja",
      targetLang: r.targetLang as "en",
    }));
  },
  upsertGlossaryEntry: async (entry: GlossaryEntry): Promise<void> => {
    const db = await libraryDb();
    await db.put("glossary", {
      id: entry.id,
      term: entry.term,
      gloss: entry.gloss,
      note: entry.note,
      sourceLang: entry.sourceLang ?? "ja",
      targetLang: entry.targetLang ?? "en",
    });
  },
  deleteGlossaryEntry: async (id: string): Promise<void> => {
    const db = await libraryDb();
    await db.delete("glossary", id);
  },

  // ── compatibility aliases for the new Reader's Desk components ──────────
  /** Alias for {@link updateConfig} — used by the new Detection tuning panel. */
  patchConfig: (patch: Partial<ConfigResponse>): Promise<ConfigResponse> =>
    apiJson<ConfigResponse>("/config", "PUT", patch),
  /** Alias for {@link detect} — used by the new Detection tuning panel. */
  runDetect: (pageId: string) => stageRequest<DetectionResponse>(`/pages/${pageId}/detect`),
};
