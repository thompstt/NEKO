import { fromApi, toApi } from "./caseConvert";

const DEBUG = localStorage.getItem("neko:debug") === "1";

function debugLog(...args: unknown[]) {
  if (DEBUG) console.debug("[neko:api]", ...args);
}

import type {
  HealthResponse, PageUploadResponse, PageDetailResponse, PageSaveResponse,
  DetectionResponse, OcrResponse, TranslationResponse, ArtifactResponse,
  RunAllResponse, StageResult, ConfigResponse, ProviderInfo, ModelInfo,
  AddModelRequest, SecretsResponse, SecretsUpdate,
  PageEdits, FontInfo,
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

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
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

async function apiJson<T>(path: string, method: string, body?: unknown): Promise<T> {
  return apiFetch<T>(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body != null ? JSON.stringify(toApi(body)) : undefined,
  });
}

async function apiFetchRaw(path: string, init?: RequestInit): Promise<Response> {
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

  listPages: () => apiFetch<PageDetailResponse[]>("/pages", { method: "GET" }),
  getPage: (pageId: string) => apiFetch<PageDetailResponse>(`/pages/${pageId}`, { method: "GET" }),
  deletePage: async (pageId: string): Promise<void> => { await apiFetchRaw(`/pages/${pageId}`, { method: "DELETE" }); },
  savePage: (pageId: string) => apiFetch<PageSaveResponse>(`/pages/${pageId}/save`, { method: "POST" }),
  loadPage: (path: string) => apiJson<PageUploadResponse>("/pages/load", "POST", { path }),
  updateRegions: (pageId: string, regions: unknown[]) => apiJson<{ count: number }>(`/pages/${pageId}/regions`, "PUT", { regions }),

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

  getConfig: () => apiFetch<ConfigResponse>("/config", { method: "GET" }),
  updateConfig: (activeProviders: Record<string, string>) => apiJson<ConfigResponse>("/config", "PUT", { activeProviders }),
  listProviders: () => apiFetch<ProviderInfo[]>("/config/providers", { method: "GET" }),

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
  finalize: async (pageId: string): Promise<Blob> => {
    const res = await apiFetchRaw(`/pages/${pageId}/finalize`, { method: "POST" });
    return res.blob();
  },
  listFonts: () => apiFetch<FontInfo[]>("/fonts", { method: "GET" }),
};
