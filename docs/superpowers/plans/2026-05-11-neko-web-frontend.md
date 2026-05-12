# Neko Web Frontend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a React + TypeScript browser frontend for neko-server with full feature parity to the Swift macOS app.

**Architecture:** Single-page app built with Vite, served as static files by neko-server (FastAPI StaticFiles mount). The server gets an `/api` prefix on all routes; legacy root paths are dual-mounted for backward compatibility with the Swift client.

**Tech Stack:** React 19, TypeScript, Vite, react-konva (canvas), TanStack Query (server state), Zustand (client state), Tailwind CSS v4, IndexedDB via idb (library persistence), Vitest (tests)

**Spec:** `docs/superpowers/specs/2026-05-11-neko-web-frontend-design.md`

---

## File Map

**Server (modify):**
- `neko-server/neko/main.py` — add `/api` router prefix, static file mount
- `neko-server/neko/api/pipeline.py` — update artifact_url paths to include `/api`

**Frontend (create in `neko-web/`):**
- `package.json`, `vite.config.ts`, `tsconfig.json`, `index.html`, `src/index.css`
- `src/main.tsx`, `src/App.tsx`
- `src/api/types.ts`, `src/api/caseConvert.ts`, `src/api/client.ts`, `src/api/eventStream.ts`
- `src/stores/workspaceStore.ts`, `src/stores/pipelineStore.ts`, `src/stores/toastStore.ts`
- `src/db/libraryDb.ts`
- `src/views/LibraryView.tsx`, `src/views/WorkspaceView.tsx`, `src/views/SettingsView.tsx`
- `src/components/shared/NavBar.tsx`, `src/components/shared/Toast.tsx`, `src/components/shared/ConnectionStatus.tsx`
- `src/components/settings/ServerTab.tsx`, `src/components/settings/ModelsTab.tsx`
- `src/components/library/SeriesList.tsx`, `src/components/library/ChapterList.tsx`, `src/components/library/PageGrid.tsx`, `src/components/library/LibraryDialogs.tsx`
- `src/components/workspace/Canvas.tsx`, `src/components/workspace/RegionOverlay.tsx`, `src/components/workspace/RegionEditor.tsx`, `src/components/workspace/PipelineToolbar.tsx`, `src/components/workspace/PageListSidebar.tsx`, `src/components/workspace/DetectionTuningPanel.tsx`

**Tests (create in `neko-web/`):**
- `src/api/__tests__/caseConvert.test.ts`
- `src/api/__tests__/client.test.ts`
- `src/api/__tests__/eventStream.test.ts`
- `src/stores/__tests__/pipelineStore.test.ts`
- `src/db/__tests__/libraryDb.test.ts`

---

### Task 1: Server API Prefix Refactor

**Files:**
- Modify: `neko-server/neko/main.py`
- Modify: `neko-server/neko/api/pipeline.py`
- Create: `neko-server/tests/test_api/test_api_prefix.py`

- [ ] **Step 1: Write test for /api prefix**

```python
# neko-server/tests/test_api/test_api_prefix.py
"""Verify all API routes are accessible under the /api prefix."""
import pytest
from httpx import AsyncClient, ASGITransport
from neko.main import create_app


@pytest.fixture
async def client(tmp_path):
    app = create_app(config_path=None)
    # Inject minimal state so routes don't crash
    from neko.runtime.event_bus import EventBus
    from neko.pipeline.session import SessionManager

    app.state.config = type("C", (), {
        "active_providers": {}, "host": "0.0.0.0", "port": 8080,
    })()
    app.state.event_bus = EventBus()
    app.state.sessions = SessionManager(tmp_path / "sessions")
    app.state.registry = type("R", (), {
        "list_providers": lambda self: [],
        "get_active_name": lambda self, s: None,
    })()
    from neko.runtime.model_registry import ModelRegistry
    app.state.model_registry = ModelRegistry(cache_dir=tmp_path / "models")
    from neko.pipeline.scheduler import PipelineScheduler
    app.state.scheduler = PipelineScheduler(
        app.state.registry, app.state.sessions
    )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_health_at_api_prefix(client):
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_pages_list_at_api_prefix(client):
    resp = await client.get("/api/pages")
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_legacy_health_still_works(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_api/test_api_prefix.py -v`
Expected: FAIL — `/api/health` returns 404

- [ ] **Step 3: Modify main.py — add /api prefix and dual mount**

In `neko-server/neko/main.py`, replace the router registration block (lines 169-173):

```python
    # Routers — new /api prefix
    from fastapi import APIRouter
    api = APIRouter(prefix="/api")
    api.include_router(pages_router)
    api.include_router(pipeline_router)
    api.include_router(config_router)
    api.include_router(events_router)
    app.include_router(api)

    # Legacy routes (backward compat for Swift client)
    app.include_router(pages_router)
    app.include_router(pipeline_router)
    app.include_router(config_router)
    app.include_router(events_router)

    # Serve web frontend if built
    from pathlib import Path as _Path
    from starlette.staticfiles import StaticFiles
    _static = _Path(__file__).resolve().parent.parent.parent / "neko-web" / "dist"
    if _static.is_dir():
        app.mount("/", StaticFiles(directory=str(_static), html=True))
```

- [ ] **Step 4: Update artifact_url in pipeline.py to include /api prefix**

In `neko-server/neko/api/pipeline.py`, update the two artifact_url strings:

Line 105: change `f"/pages/{page_id}/artifacts/inpaint"` to `f"/api/pages/{page_id}/artifacts/inpaint"`

Line 118: change `f"/pages/{page_id}/artifacts/render"` to `f"/api/pages/{page_id}/artifacts/render"`

- [ ] **Step 5: Run the new tests**

Run: `cd neko-server && python -m pytest tests/test_api/test_api_prefix.py -v`
Expected: All 3 tests PASS

- [ ] **Step 6: Run existing test suite to verify nothing broke**

Run: `cd neko-server && python -m pytest tests/ -v --ignore=tests/test_api/test_api_prefix.py`
Expected: All existing tests PASS (dual mount preserves old routes)

- [ ] **Step 7: Commit**

```bash
git add neko-server/neko/main.py neko-server/neko/api/pipeline.py neko-server/tests/test_api/test_api_prefix.py
git commit -m "Add /api prefix to all routes, serve static frontend"
```

---

### Task 2: Scaffold neko-web Project

**Files:**
- Create: `neko-web/` directory with Vite React TypeScript template + dependencies

- [ ] **Step 1: Scaffold with Vite**

```bash
cd C:\Users\Thompson\Desktop\NEKO
npm create vite@latest neko-web -- --template react-ts
```

- [ ] **Step 2: Install dependencies**

```bash
cd neko-web
npm install react-router @tanstack/react-query zustand konva react-konva idb
npm install -D tailwindcss @tailwindcss/vite vitest fake-indexeddb @types/node
```

- [ ] **Step 3: Clean up template boilerplate**

Delete these generated files:
- `src/App.css`
- `src/assets/react.svg`
- `public/vite.svg`

- [ ] **Step 4: Configure Vite with Tailwind and API proxy**

Replace `neko-web/vite.config.ts`:

```typescript
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8080",
        changeOrigin: true,
      },
    },
  },
  test: {
    globals: true,
    environment: "jsdom",
  },
});
```

- [ ] **Step 5: Configure TypeScript**

Replace `neko-web/tsconfig.json`:

```json
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "moduleResolution": "bundler",
    "jsx": "react-jsx",
    "strict": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true,
    "skipLibCheck": true,
    "types": ["vitest/globals"]
  },
  "include": ["src"]
}
```

- [ ] **Step 6: Set up Tailwind CSS entry**

Replace `neko-web/src/index.css`:

```css
@import "tailwindcss";
```

- [ ] **Step 7: Create minimal App and entry point**

Replace `neko-web/src/App.tsx`:

```tsx
export default function App() {
  return <div className="p-8 text-lg">neko-web</div>;
}
```

Replace `neko-web/src/main.tsx`:

```tsx
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./index.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
```

- [ ] **Step 8: Verify dev server starts**

Run: `cd neko-web && npm run dev`
Expected: Vite dev server starts at http://localhost:5173, page shows "neko-web"

- [ ] **Step 9: Verify TypeScript compiles**

Run: `cd neko-web && npx tsc --noEmit`
Expected: No errors

- [ ] **Step 10: Commit**

```bash
git add neko-web/
git commit -m "Scaffold neko-web with Vite, React 19, TypeScript, Tailwind"
```

---

### Task 3: API Types, Case Conversion & REST Client

**Files:**
- Create: `neko-web/src/api/caseConvert.ts`
- Create: `neko-web/src/api/types.ts`
- Create: `neko-web/src/api/client.ts`
- Test: `neko-web/src/api/__tests__/caseConvert.test.ts`
- Test: `neko-web/src/api/__tests__/client.test.ts`

- [ ] **Step 1: Write caseConvert tests**

```typescript
// neko-web/src/api/__tests__/caseConvert.test.ts
import { describe, it, expect } from "vitest";
import { fromApi, toApi } from "../caseConvert";

describe("fromApi (snake_case -> camelCase)", () => {
  it("converts flat object keys", () => {
    expect(fromApi({ page_id: "abc", created_at: "2025-01-01" })).toEqual({
      pageId: "abc",
      createdAt: "2025-01-01",
    });
  });

  it("converts nested objects", () => {
    expect(fromApi({ font_hints: { text_color: [0, 0, 0] } })).toEqual({
      fontHints: { textColor: [0, 0, 0] },
    });
  });

  it("converts arrays of objects", () => {
    expect(fromApi([{ region_type: "bubble" }])).toEqual([
      { regionType: "bubble" },
    ]);
  });

  it("passes through primitives", () => {
    expect(fromApi(42)).toBe(42);
    expect(fromApi("hello")).toBe("hello");
    expect(fromApi(null)).toBe(null);
  });
});

describe("toApi (camelCase -> snake_case)", () => {
  it("converts flat object keys", () => {
    expect(toApi({ pageId: "abc", createdAt: "2025-01-01" })).toEqual({
      page_id: "abc",
      created_at: "2025-01-01",
    });
  });

  it("converts nested objects", () => {
    expect(toApi({ fontHints: { textColor: [0, 0, 0] } })).toEqual({
      font_hints: { text_color: [0, 0, 0] },
    });
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-web && npx vitest run src/api/__tests__/caseConvert.test.ts`
Expected: FAIL — module not found

- [ ] **Step 3: Implement caseConvert**

```typescript
// neko-web/src/api/caseConvert.ts
export function fromApi<T = unknown>(data: unknown): T {
  if (Array.isArray(data)) return data.map(fromApi) as T;
  if (data !== null && typeof data === "object") {
    return Object.fromEntries(
      Object.entries(data as Record<string, unknown>).map(([k, v]) => [
        k.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase()),
        fromApi(v),
      ]),
    ) as T;
  }
  return data as T;
}

export function toApi(data: unknown): unknown {
  if (Array.isArray(data)) return data.map(toApi);
  if (data !== null && typeof data === "object") {
    return Object.fromEntries(
      Object.entries(data as Record<string, unknown>).map(([k, v]) => [
        k.replace(/[A-Z]/g, (c) => `_${c.toLowerCase()}`),
        toApi(v),
      ]),
    );
  }
  return data;
}
```

- [ ] **Step 4: Run caseConvert tests**

Run: `cd neko-web && npx vitest run src/api/__tests__/caseConvert.test.ts`
Expected: All PASS

- [ ] **Step 5: Create API types**

```typescript
// neko-web/src/api/types.ts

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
}

export interface TextRegion {
  boundingBox: [number, number, number, number];
  contourPoints: [number, number][];
  regionType: RegionType;
  blockType: BlockType;
  confidence: number;
  fontHints: FontHints | null;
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

export interface TranslationResponse {
  translations: TranslatedText[];
}

export interface ArtifactResponse {
  artifactUrl: string;
}

export interface RunAllResponse {
  completedStages: string[];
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
}

export interface ProviderInfo {
  name: string;
  stage: PipelineStage;
  resourceType: ResourceType;
  status: ProviderStatus;
  loadProgress: number | null;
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

// --- SSE events ---

export type ServerEvent =
  | { type: "model_loading"; stage: string; provider: string }
  | { type: "model_loaded"; stage: string; provider: string }
  | { type: "model_load_error"; stage: string; provider: string; error: string }
  | { type: "stage_progress"; stage: string; progress: number; message: string }
  | { type: "stage_completed"; pageId: string; stage: string }
  | { type: "model_download_progress"; modelId: string; progress: number }
  | { type: "model_download_complete"; modelId: string }
  | { type: "model_download_cancelled"; modelId: string }
  | { type: "model_download_error"; modelId: string; error: string };
```

- [ ] **Step 6: Write client tests**

```typescript
// neko-web/src/api/__tests__/client.test.ts
import { describe, it, expect, vi, beforeEach } from "vitest";

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

// Must import AFTER stubbing fetch
import { api, ApiError } from "../client";

beforeEach(() => {
  mockFetch.mockReset();
  localStorage.clear();
});

describe("api.health", () => {
  it("returns health response", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ status: "ok", version: "0.1.0" }),
    });
    const result = await api.health();
    expect(result).toEqual({ status: "ok", version: "0.1.0" });
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/health",
      expect.objectContaining({ method: "GET" }),
    );
  });
});

describe("api.uploadPage", () => {
  it("sends multipart form data", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 201,
      json: async () => ({ page_id: "abc", created_at: "2025-01-01T00:00:00" }),
    });
    const file = new File(["img"], "test.png", { type: "image/png" });
    const result = await api.uploadPage(file);
    expect(result.pageId).toBe("abc");
    const [, opts] = mockFetch.mock.calls[0];
    expect(opts.body).toBeInstanceOf(FormData);
  });
});

describe("api.detect (stage with 202 handling)", () => {
  it("returns loading result on 202", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 202,
      json: async () => ({ status: "loading", model: "rtdetr" }),
    });
    const result = await api.detect("page-1");
    expect(result.loading).toBe(true);
    if (result.loading) expect(result.model).toBe("rtdetr");
  });

  it("returns data on 200", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        regions: [
          {
            bounding_box: [0, 0, 1, 1],
            contour_points: [],
            region_type: "bubble",
            block_type: "text",
            confidence: 0.9,
            font_hints: null,
          },
        ],
      }),
    });
    const result = await api.detect("page-1");
    expect(result.loading).toBe(false);
    if (!result.loading) {
      expect(result.data.regions).toHaveLength(1);
      expect(result.data.regions[0].regionType).toBe("bubble");
    }
  });
});

describe("api error handling", () => {
  it("throws ApiError on non-ok response", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: false,
      status: 404,
      json: async () => ({ detail: "Page not found" }),
    });
    await expect(api.getPage("missing")).rejects.toThrow(ApiError);
    await expect(api.getPage("missing")).rejects.toThrow(
      expect.objectContaining({ status: 404 }),
    );
  });
});

describe("auth header", () => {
  it("includes bearer token when set", async () => {
    localStorage.setItem("authToken", "secret123");
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ status: "ok", version: "0.1.0" }),
    });
    await api.health();
    const [, opts] = mockFetch.mock.calls[0];
    expect(opts.headers.Authorization).toBe("Bearer secret123");
  });
});
```

- [ ] **Step 7: Run client tests to verify they fail**

Run: `cd neko-web && npx vitest run src/api/__tests__/client.test.ts`
Expected: FAIL — module not found

- [ ] **Step 8: Implement API client**

```typescript
// neko-web/src/api/client.ts
import { fromApi, toApi } from "./caseConvert";
import type {
  HealthResponse,
  PageUploadResponse,
  PageDetailResponse,
  PageSaveResponse,
  DetectionResponse,
  OcrResponse,
  TranslationResponse,
  ArtifactResponse,
  RunAllResponse,
  StageResult,
  ConfigResponse,
  ProviderInfo,
  ModelInfo,
  AddModelRequest,
} from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: string,
  ) {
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
  const res = await fetch(`${getBaseUrl()}/api${path}`, {
    ...init,
    headers: { ...authHeaders(), ...init?.headers },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    throw new ApiError(res.status, body.detail ?? res.statusText);
  }
  const json = await res.json();
  return fromApi<T>(json);
}

async function apiJson<T>(
  path: string,
  method: string,
  body?: unknown,
): Promise<T> {
  return apiFetch<T>(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body != null ? JSON.stringify(toApi(body)) : undefined,
  });
}

async function apiFetchRaw(
  path: string,
  init?: RequestInit,
): Promise<Response> {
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

async function stageRequest<T>(
  path: string,
): Promise<StageResult<T>> {
  const res = await fetch(`${getBaseUrl()}/api${path}`, {
    method: "POST",
    headers: authHeaders(),
  });
  if (res.status === 202) {
    const body = await res.json();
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
  // Health
  health: () => apiFetch<HealthResponse>("/health", { method: "GET" }),

  // Pages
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

  getPage: (pageId: string) =>
    apiFetch<PageDetailResponse>(`/pages/${pageId}`, { method: "GET" }),

  deletePage: async (pageId: string): Promise<void> => {
    await apiFetchRaw(`/pages/${pageId}`, { method: "DELETE" });
  },

  savePage: (pageId: string) =>
    apiFetch<PageSaveResponse>(`/pages/${pageId}/save`, { method: "POST" }),

  loadPage: (path: string) =>
    apiJson<PageUploadResponse>("/pages/load", "POST", { path }),

  updateRegions: (pageId: string, regions: unknown[]) =>
    apiJson<{ count: number }>(`/pages/${pageId}/regions`, "PUT", { regions }),

  getArtifactBlob: async (pageId: string, stage: string): Promise<Blob> => {
    const res = await apiFetchRaw(`/pages/${pageId}/artifacts/${stage}`);
    return res.blob();
  },

  getArtifactJson: <T>(pageId: string, stage: string) =>
    apiFetch<T>(`/pages/${pageId}/artifacts/${stage}`, { method: "GET" }),

  getMask: async (pageId: string): Promise<Blob> => {
    const res = await apiFetchRaw(`/pages/${pageId}/mask`);
    return res.blob();
  },

  // Pipeline stages
  detect: (pageId: string) =>
    stageRequest<DetectionResponse>(`/pages/${pageId}/detect`),

  ocr: (pageId: string) =>
    stageRequest<OcrResponse>(`/pages/${pageId}/ocr`),

  translate: (pageId: string) =>
    stageRequest<TranslationResponse>(`/pages/${pageId}/translate`),

  inpaint: (pageId: string) =>
    stageRequest<ArtifactResponse>(`/pages/${pageId}/inpaint`),

  render: (pageId: string) =>
    stageRequest<ArtifactResponse>(`/pages/${pageId}/render`),

  runAll: (pageId: string) =>
    apiJson<RunAllResponse>(`/pages/${pageId}/run-all`, "POST"),

  // Config
  getConfig: () => apiFetch<ConfigResponse>("/config", { method: "GET" }),

  updateConfig: (activeProviders: Record<string, string>) =>
    apiJson<ConfigResponse>("/config", "PUT", { activeProviders }),

  listProviders: () =>
    apiFetch<ProviderInfo[]>("/config/providers", { method: "GET" }),

  // Models
  listModels: () =>
    apiFetch<ModelInfo[]>("/config/models", { method: "GET" }),

  addModel: (req: AddModelRequest) =>
    apiJson<ModelInfo>("/config/models", "POST", req),

  deleteModel: async (modelId: string): Promise<void> => {
    await apiFetchRaw(`/config/models/${modelId}`, { method: "DELETE" });
  },

  downloadModel: (modelId: string) =>
    apiFetch<{ status: string; modelId: string }>(
      `/config/models/${modelId}/download`,
      { method: "POST" },
    ),

  cancelDownload: (modelId: string) =>
    apiFetch<{ status: string; modelId: string }>(
      `/config/models/${modelId}/download/cancel`,
      { method: "POST" },
    ),

  deleteModelCache: (modelId: string) =>
    apiFetch<{ status: string; modelId: string }>(
      `/config/models/${modelId}/cache`,
      { method: "DELETE" },
    ),
};
```

- [ ] **Step 9: Run all API tests**

Run: `cd neko-web && npx vitest run src/api/__tests__/`
Expected: All PASS

- [ ] **Step 10: Commit**

```bash
git add neko-web/src/api/
git commit -m "Add API types, case conversion, and REST client with tests"
```

---

### Task 4: SSE Event Stream

**Files:**
- Create: `neko-web/src/api/eventStream.ts`
- Test: `neko-web/src/api/__tests__/eventStream.test.ts`

- [ ] **Step 1: Write eventStream tests**

```typescript
// neko-web/src/api/__tests__/eventStream.test.ts
import { describe, it, expect, vi, beforeEach } from "vitest";
import { EventStream } from "../eventStream";

function mockSSEResponse(lines: string[]): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    start(controller) {
      for (const line of lines) {
        controller.enqueue(encoder.encode(line + "\n"));
      }
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

beforeEach(() => {
  mockFetch.mockReset();
  localStorage.clear();
});

describe("EventStream", () => {
  it("parses SSE data lines into events", async () => {
    const event = JSON.stringify({
      type: "stage_completed",
      page_id: "p1",
      stage: "detect",
    });
    mockFetch.mockResolvedValueOnce(
      mockSSEResponse([`data: ${event}`, ""]),
    );

    const es = new EventStream();
    const events: unknown[] = [];
    es.onEvent = (e) => events.push(e);
    await es.connect();

    expect(events).toHaveLength(1);
    expect(events[0]).toEqual({
      type: "stage_completed",
      pageId: "p1",
      stage: "detect",
    });
  });

  it("ignores keepalive comments", async () => {
    mockFetch.mockResolvedValueOnce(
      mockSSEResponse([": keepalive", ""]),
    );

    const es = new EventStream();
    const events: unknown[] = [];
    es.onEvent = (e) => events.push(e);
    await es.connect();

    expect(events).toHaveLength(0);
  });

  it("includes auth header when token is set", async () => {
    localStorage.setItem("authToken", "tok");
    mockFetch.mockResolvedValueOnce(mockSSEResponse([]));

    const es = new EventStream();
    await es.connect();

    const [, opts] = mockFetch.mock.calls[0];
    expect(opts.headers.Authorization).toBe("Bearer tok");
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-web && npx vitest run src/api/__tests__/eventStream.test.ts`
Expected: FAIL — module not found

- [ ] **Step 3: Implement EventStream**

```typescript
// neko-web/src/api/eventStream.ts
import { fromApi } from "./caseConvert";
import type { ServerEvent } from "./types";

export class EventStream {
  private controller: AbortController | null = null;
  private reconnectDelay = 1000;
  private maxReconnectDelay = 30000;
  private _autoReconnect = true;

  onEvent: (event: ServerEvent) => void = () => {};
  onConnected: () => void = () => {};
  onDisconnected: () => void = () => {};

  private getUrl(pageId?: string): string {
    const base = localStorage.getItem("serverUrl") || "";
    return pageId ? `${base}/api/events/${pageId}` : `${base}/api/events`;
  }

  private getHeaders(): Record<string, string> {
    const token = localStorage.getItem("authToken");
    return token ? { Authorization: `Bearer ${token}` } : {};
  }

  async connect(pageId?: string): Promise<void> {
    this.controller = new AbortController();
    try {
      const res = await fetch(this.getUrl(pageId), {
        headers: this.getHeaders(),
        signal: this.controller.signal,
      });
      if (!res.ok || !res.body) return;
      this.onConnected();
      this.reconnectDelay = 1000;

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split("\n");
        buffer = lines.pop()!;

        for (const line of lines) {
          if (line.startsWith("data: ")) {
            const json = line.slice(6).trim();
            if (json) {
              try {
                const event = fromApi<ServerEvent>(JSON.parse(json));
                this.onEvent(event);
              } catch { /* skip malformed */ }
            }
          }
        }
      }
    } catch (err) {
      if ((err as Error).name === "AbortError") return;
    } finally {
      this.onDisconnected();
    }

    if (this._autoReconnect && !this.controller?.signal.aborted) {
      await new Promise((r) => setTimeout(r, this.reconnectDelay));
      this.reconnectDelay = Math.min(
        this.reconnectDelay * 2,
        this.maxReconnectDelay,
      );
      this.connect(pageId);
    }
  }

  disconnect(): void {
    this._autoReconnect = false;
    this.controller?.abort();
  }
}
```

- [ ] **Step 4: Run eventStream tests**

Run: `cd neko-web && npx vitest run src/api/__tests__/eventStream.test.ts`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/api/eventStream.ts neko-web/src/api/__tests__/eventStream.test.ts
git commit -m "Add SSE event stream client with auto-reconnect"
```

---

### Task 5: Zustand Stores

**Files:**
- Create: `neko-web/src/stores/workspaceStore.ts`
- Create: `neko-web/src/stores/pipelineStore.ts`
- Create: `neko-web/src/stores/toastStore.ts`
- Test: `neko-web/src/stores/__tests__/pipelineStore.test.ts`

- [ ] **Step 1: Write pipelineStore tests**

```typescript
// neko-web/src/stores/__tests__/pipelineStore.test.ts
import { describe, it, expect, beforeEach } from "vitest";
import { usePipelineStore } from "../pipelineStore";

beforeEach(() => {
  usePipelineStore.setState(usePipelineStore.getInitialState());
});

describe("pipelineStore", () => {
  it("initializes with empty completed stages", () => {
    const state = usePipelineStore.getState();
    expect(state.completedStages).toEqual(new Set());
    expect(state.runningStage).toBeNull();
  });

  it("sets completed stages", () => {
    usePipelineStore.getState().setCompletedStages(["detect", "ocr"]);
    expect(usePipelineStore.getState().completedStages).toEqual(
      new Set(["detect", "ocr"]),
    );
  });

  it("marks a stage as running", () => {
    usePipelineStore.getState().startStage("detect");
    expect(usePipelineStore.getState().runningStage).toBe("detect");
  });

  it("completes a stage", () => {
    usePipelineStore.getState().startStage("detect");
    usePipelineStore.getState().completeStage("detect");
    expect(usePipelineStore.getState().runningStage).toBeNull();
    expect(usePipelineStore.getState().completedStages.has("detect")).toBe(true);
  });

  it("sets loading model", () => {
    usePipelineStore.getState().setLoadingModel("rtdetr");
    expect(usePipelineStore.getState().loadingModel).toBe("rtdetr");
  });

  it("sets error", () => {
    usePipelineStore.getState().setError("Something failed");
    expect(usePipelineStore.getState().error).toBe("Something failed");
  });

  it("resets state", () => {
    usePipelineStore.getState().setCompletedStages(["detect"]);
    usePipelineStore.getState().startStage("ocr");
    usePipelineStore.getState().reset();
    expect(usePipelineStore.getState().completedStages).toEqual(new Set());
    expect(usePipelineStore.getState().runningStage).toBeNull();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-web && npx vitest run src/stores/__tests__/pipelineStore.test.ts`
Expected: FAIL — module not found

- [ ] **Step 3: Implement pipelineStore**

```typescript
// neko-web/src/stores/pipelineStore.ts
import { create } from "zustand";
import type { PipelineStage } from "../api/types";

interface PipelineState {
  completedStages: Set<PipelineStage>;
  runningStage: PipelineStage | null;
  loadingModel: string | null;
  error: string | null;

  setCompletedStages: (stages: string[]) => void;
  startStage: (stage: PipelineStage) => void;
  completeStage: (stage: PipelineStage) => void;
  setLoadingModel: (model: string | null) => void;
  setError: (error: string | null) => void;
  reset: () => void;
}

const initialState = {
  completedStages: new Set<PipelineStage>(),
  runningStage: null as PipelineStage | null,
  loadingModel: null as string | null,
  error: null as string | null,
};

export const usePipelineStore = create<PipelineState>()((set) => ({
  ...initialState,

  setCompletedStages: (stages) =>
    set({ completedStages: new Set(stages as PipelineStage[]) }),

  startStage: (stage) => set({ runningStage: stage, error: null }),

  completeStage: (stage) =>
    set((s) => ({
      completedStages: new Set([...s.completedStages, stage]),
      runningStage: s.runningStage === stage ? null : s.runningStage,
      loadingModel: null,
    })),

  setLoadingModel: (model) => set({ loadingModel: model }),

  setError: (error) => set({ error, runningStage: null, loadingModel: null }),

  reset: () => set(initialState),
}));
```

- [ ] **Step 4: Run pipelineStore tests**

Run: `cd neko-web && npx vitest run src/stores/__tests__/pipelineStore.test.ts`
Expected: All PASS

- [ ] **Step 5: Implement workspaceStore**

```typescript
// neko-web/src/stores/workspaceStore.ts
import { create } from "zustand";

interface WorkspaceState {
  pageId: string | null;
  scale: number;
  position: { x: number; y: number };
  selectedRegionIndex: number | null;
  drawMode: boolean;
  showMask: boolean;
  showOriginal: boolean;

  setPageId: (id: string | null) => void;
  setScale: (scale: number) => void;
  setPosition: (pos: { x: number; y: number }) => void;
  selectRegion: (index: number | null) => void;
  toggleDrawMode: () => void;
  toggleMask: () => void;
  toggleOriginal: () => void;
  resetView: () => void;
}

export const useWorkspaceStore = create<WorkspaceState>()((set) => ({
  pageId: null,
  scale: 1,
  position: { x: 0, y: 0 },
  selectedRegionIndex: null,
  drawMode: false,
  showMask: false,
  showOriginal: true,

  setPageId: (id) => set({ pageId: id }),
  setScale: (scale) => set({ scale }),
  setPosition: (position) => set({ position }),
  selectRegion: (index) => set({ selectedRegionIndex: index }),
  toggleDrawMode: () => set((s) => ({ drawMode: !s.drawMode })),
  toggleMask: () => set((s) => ({ showMask: !s.showMask })),
  toggleOriginal: () => set((s) => ({ showOriginal: !s.showOriginal })),
  resetView: () => set({ scale: 1, position: { x: 0, y: 0 } }),
}));
```

- [ ] **Step 6: Implement toastStore**

```typescript
// neko-web/src/stores/toastStore.ts
import { create } from "zustand";

interface Toast {
  id: number;
  message: string;
  type: "error" | "success" | "info";
}

interface ToastState {
  toasts: Toast[];
  show: (message: string, type?: Toast["type"]) => void;
  dismiss: (id: number) => void;
}

let nextId = 0;

export const useToastStore = create<ToastState>()((set) => ({
  toasts: [],

  show: (message, type = "info") => {
    const id = nextId++;
    set((s) => ({ toasts: [...s.toasts, { id, message, type }] }));
    setTimeout(() => {
      set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
    }, 5000);
  },

  dismiss: (id) =>
    set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}));
```

- [ ] **Step 7: Run all store tests**

Run: `cd neko-web && npx vitest run src/stores/`
Expected: All PASS

- [ ] **Step 8: Commit**

```bash
git add neko-web/src/stores/
git commit -m "Add Zustand stores for pipeline, workspace, and toast state"
```

---

### Task 6: IndexedDB Library Persistence

**Files:**
- Create: `neko-web/src/db/libraryDb.ts`
- Test: `neko-web/src/db/__tests__/libraryDb.test.ts`

- [ ] **Step 1: Write libraryDb tests**

```typescript
// neko-web/src/db/__tests__/libraryDb.test.ts
import "fake-indexeddb/auto";
import { describe, it, expect, beforeEach } from "vitest";
import { libraryDb, type Series, type Chapter } from "../libraryDb";

beforeEach(async () => {
  const db = await libraryDb();
  const tx = db.transaction(["series", "chapters", "pages"], "readwrite");
  await tx.objectStore("series").clear();
  await tx.objectStore("chapters").clear();
  await tx.objectStore("pages").clear();
  await tx.done;
});

describe("series CRUD", () => {
  it("creates and retrieves a series", async () => {
    const db = await libraryDb();
    const series: Series = {
      id: crypto.randomUUID(),
      name: "Test Manga",
      sourceLanguage: "ja",
      targetLanguage: "en",
      createdAt: new Date(),
      updatedAt: new Date(),
    };
    await db.put("series", series);
    const fetched = await db.get("series", series.id);
    expect(fetched?.name).toBe("Test Manga");
  });

  it("lists all series", async () => {
    const db = await libraryDb();
    const s1: Series = {
      id: crypto.randomUUID(),
      name: "A",
      sourceLanguage: "ja",
      targetLanguage: "en",
      createdAt: new Date(),
      updatedAt: new Date(),
    };
    const s2: Series = { ...s1, id: crypto.randomUUID(), name: "B" };
    await db.put("series", s1);
    await db.put("series", s2);
    const all = await db.getAll("series");
    expect(all).toHaveLength(2);
  });

  it("deletes a series", async () => {
    const db = await libraryDb();
    const id = crypto.randomUUID();
    await db.put("series", {
      id,
      name: "X",
      sourceLanguage: "ja",
      targetLanguage: "en",
      createdAt: new Date(),
      updatedAt: new Date(),
    });
    await db.delete("series", id);
    expect(await db.get("series", id)).toBeUndefined();
  });
});

describe("chapters", () => {
  it("retrieves chapters by series ID", async () => {
    const db = await libraryDb();
    const seriesId = crypto.randomUUID();
    const ch: Chapter = {
      id: crypto.randomUUID(),
      seriesId,
      number: 1,
      pageIds: [],
      createdAt: new Date(),
      updatedAt: new Date(),
    };
    await db.put("chapters", ch);
    const results = await db.getAllFromIndex("chapters", "by-series", seriesId);
    expect(results).toHaveLength(1);
    expect(results[0].number).toBe(1);
  });
});

describe("pages", () => {
  it("retrieves pages by chapter ID", async () => {
    const db = await libraryDb();
    const chapterId = crypto.randomUUID();
    await db.put("pages", {
      id: crypto.randomUUID(),
      chapterId,
      serverPageId: "srv-1",
      sortOrder: 0,
    });
    const results = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    expect(results).toHaveLength(1);
    expect(results[0].serverPageId).toBe("srv-1");
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-web && npx vitest run src/db/__tests__/libraryDb.test.ts`
Expected: FAIL — module not found

- [ ] **Step 3: Implement libraryDb**

```typescript
// neko-web/src/db/libraryDb.ts
import { openDB, type IDBPDatabase, type DBSchema } from "idb";

export interface Series {
  id: string;
  name: string;
  author?: string;
  notes?: string;
  sourceLanguage: string;
  targetLanguage: string;
  createdAt: Date;
  updatedAt: Date;
}

export interface Chapter {
  id: string;
  seriesId: string;
  number: number;
  title?: string;
  sourceLanguage?: string;
  targetLanguage?: string;
  createdAt: Date;
  updatedAt: Date;
  pageIds: string[];
}

export interface LibraryPage {
  id: string;
  chapterId: string;
  serverPageId: string;
  originalBlob?: Blob;
  thumbnailBlob?: Blob;
  sortOrder: number;
}

interface NekoLibraryDB extends DBSchema {
  series: {
    key: string;
    value: Series;
    indexes: { "by-updated": Date };
  };
  chapters: {
    key: string;
    value: Chapter;
    indexes: { "by-series": string };
  };
  pages: {
    key: string;
    value: LibraryPage;
    indexes: { "by-chapter": string };
  };
}

let dbPromise: Promise<IDBPDatabase<NekoLibraryDB>> | null = null;

export function libraryDb(): Promise<IDBPDatabase<NekoLibraryDB>> {
  if (!dbPromise) {
    dbPromise = openDB<NekoLibraryDB>("neko-library", 1, {
      upgrade(db) {
        const seriesStore = db.createObjectStore("series", { keyPath: "id" });
        seriesStore.createIndex("by-updated", "updatedAt");

        const chaptersStore = db.createObjectStore("chapters", {
          keyPath: "id",
        });
        chaptersStore.createIndex("by-series", "seriesId");

        const pagesStore = db.createObjectStore("pages", { keyPath: "id" });
        pagesStore.createIndex("by-chapter", "chapterId");
      },
    });
  }
  return dbPromise;
}

export async function exportLibrary(): Promise<string> {
  const db = await libraryDb();
  const series = await db.getAll("series");
  const chapters = await db.getAll("chapters");
  const pages = (await db.getAll("pages")).map(({ thumbnailBlob: _, ...p }) => p);
  return JSON.stringify({ series, chapters, pages }, null, 2);
}

export async function importLibrary(json: string): Promise<void> {
  const data = JSON.parse(json);
  const db = await libraryDb();
  const tx = db.transaction(["series", "chapters", "pages"], "readwrite");
  for (const s of data.series) await tx.objectStore("series").put(s);
  for (const c of data.chapters) await tx.objectStore("chapters").put(c);
  for (const p of data.pages) await tx.objectStore("pages").put(p);
  await tx.done;
}
```

- [ ] **Step 4: Run libraryDb tests**

Run: `cd neko-web && npx vitest run src/db/__tests__/libraryDb.test.ts`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/db/
git commit -m "Add IndexedDB library persistence for series, chapters, and pages"
```

---

### Task 7: App Shell & Routing

**Files:**
- Create: `neko-web/src/components/shared/NavBar.tsx`
- Create: `neko-web/src/components/shared/Toast.tsx`
- Create: `neko-web/src/components/shared/ConnectionStatus.tsx`
- Update: `neko-web/src/App.tsx`
- Update: `neko-web/src/main.tsx`

- [ ] **Step 1: Create NavBar**

```tsx
// neko-web/src/components/shared/NavBar.tsx
import { Link, useLocation } from "react-router";
import ConnectionStatus from "./ConnectionStatus";

const NAV_ITEMS = [
  { path: "/", label: "Library" },
  { path: "/settings", label: "Settings" },
];

export default function NavBar() {
  const location = useLocation();

  return (
    <nav className="flex items-center gap-6 border-b border-neutral-700 bg-neutral-900 px-6 py-3">
      <span className="text-lg font-bold tracking-wide text-white">NEKO</span>
      {NAV_ITEMS.map((item) => (
        <Link
          key={item.path}
          to={item.path}
          className={`text-sm ${
            location.pathname === item.path
              ? "text-white"
              : "text-neutral-400 hover:text-neutral-200"
          }`}
        >
          {item.label}
        </Link>
      ))}
      <div className="ml-auto">
        <ConnectionStatus />
      </div>
    </nav>
  );
}
```

- [ ] **Step 2: Create ConnectionStatus**

```tsx
// neko-web/src/components/shared/ConnectionStatus.tsx
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";

export default function ConnectionStatus() {
  const { data, isError } = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 10_000,
    retry: false,
  });

  const connected = !!data && !isError;

  return (
    <div className="flex items-center gap-2 text-xs">
      <span
        className={`h-2 w-2 rounded-full ${
          connected ? "bg-green-500" : "bg-red-500"
        }`}
      />
      <span className="text-neutral-400">
        {connected ? `v${data.version}` : "disconnected"}
      </span>
    </div>
  );
}
```

- [ ] **Step 3: Create Toast**

```tsx
// neko-web/src/components/shared/Toast.tsx
import { useToastStore } from "../../stores/toastStore";

const COLORS = {
  error: "bg-red-900 border-red-700",
  success: "bg-green-900 border-green-700",
  info: "bg-neutral-800 border-neutral-600",
};

export default function Toast() {
  const toasts = useToastStore((s) => s.toasts);
  const dismiss = useToastStore((s) => s.dismiss);

  if (toasts.length === 0) return null;

  return (
    <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2">
      {toasts.map((t) => (
        <div
          key={t.id}
          className={`rounded border px-4 py-2 text-sm text-white shadow-lg ${COLORS[t.type]}`}
          onClick={() => dismiss(t.id)}
        >
          {t.message}
        </div>
      ))}
    </div>
  );
}
```

- [ ] **Step 4: Create placeholder views**

```tsx
// neko-web/src/views/LibraryView.tsx
export default function LibraryView() {
  return <div className="p-6 text-neutral-300">Library</div>;
}
```

```tsx
// neko-web/src/views/WorkspaceView.tsx
export default function WorkspaceView() {
  return <div className="p-6 text-neutral-300">Workspace</div>;
}
```

```tsx
// neko-web/src/views/SettingsView.tsx
export default function SettingsView() {
  return <div className="p-6 text-neutral-300">Settings</div>;
}
```

- [ ] **Step 5: Update App.tsx with routing**

```tsx
// neko-web/src/App.tsx
import { Routes, Route } from "react-router";
import NavBar from "./components/shared/NavBar";
import Toast from "./components/shared/Toast";
import LibraryView from "./views/LibraryView";
import WorkspaceView from "./views/WorkspaceView";
import SettingsView from "./views/SettingsView";

export default function App() {
  return (
    <div className="flex h-screen flex-col bg-neutral-950 text-white">
      <NavBar />
      <main className="flex-1 overflow-hidden">
        <Routes>
          <Route path="/" element={<LibraryView />} />
          <Route path="/workspace/:pageId" element={<WorkspaceView />} />
          <Route path="/settings" element={<SettingsView />} />
        </Routes>
      </main>
      <Toast />
    </div>
  );
}
```

- [ ] **Step 6: Update main.tsx with providers**

```tsx
// neko-web/src/main.tsx
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./App";
import "./index.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: false,
    },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
```

- [ ] **Step 7: Verify in browser**

Run: `cd neko-web && npm run dev`
Open http://localhost:5173 — NavBar shows "NEKO", "Library", "Settings" links. Connection status shows red dot (no server running). Clicking links navigates between placeholder views.

- [ ] **Step 8: Commit**

```bash
git add neko-web/src/
git commit -m "Add app shell with routing, nav bar, toast, and connection status"
```

---

### Task 8: Settings View

**Files:**
- Create: `neko-web/src/components/settings/ServerTab.tsx`
- Create: `neko-web/src/components/settings/ModelsTab.tsx`
- Update: `neko-web/src/views/SettingsView.tsx`

- [ ] **Step 1: Create ServerTab**

```tsx
// neko-web/src/components/settings/ServerTab.tsx
import { useState, useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";

export default function ServerTab() {
  const [url, setUrl] = useState(localStorage.getItem("serverUrl") || "");
  const [token, setToken] = useState(localStorage.getItem("authToken") || "");
  const queryClient = useQueryClient();

  useEffect(() => {
    localStorage.setItem("serverUrl", url);
  }, [url]);

  useEffect(() => {
    localStorage.setItem("authToken", token);
  }, [token]);

  return (
    <div className="max-w-md space-y-4">
      <div>
        <label className="mb-1 block text-sm text-neutral-400">
          Server URL
        </label>
        <input
          className="w-full rounded bg-neutral-800 px-3 py-2 text-sm text-white focus:outline-none focus:ring-1 focus:ring-blue-500"
          placeholder="http://localhost:8080"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
        />
        <p className="mt-1 text-xs text-neutral-500">
          Leave empty for same-origin (default)
        </p>
      </div>
      <div>
        <label className="mb-1 block text-sm text-neutral-400">
          Auth Token
        </label>
        <input
          type="password"
          className="w-full rounded bg-neutral-800 px-3 py-2 text-sm text-white focus:outline-none focus:ring-1 focus:ring-blue-500"
          placeholder="Optional"
          value={token}
          onChange={(e) => setToken(e.target.value)}
        />
      </div>
      <button
        className="rounded bg-blue-600 px-4 py-2 text-sm hover:bg-blue-700"
        onClick={() => queryClient.invalidateQueries({ queryKey: ["health"] })}
      >
        Test Connection
      </button>
    </div>
  );
}
```

- [ ] **Step 2: Create ModelsTab**

```tsx
// neko-web/src/components/settings/ModelsTab.tsx
import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useToastStore } from "../../stores/toastStore";
import { EventStream } from "../../api/eventStream";
import type { ModelInfo, ServerEvent } from "../../api/types";

const STAGE_ORDER = ["detect", "ocr", "translate", "inpaint", "render"];

function ModelRow({ model, onAction }: { model: ModelInfo; onAction: () => void }) {
  const toast = useToastStore((s) => s.show);

  const handleDownload = async () => {
    try {
      await api.downloadModel(model.id);
      onAction();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  const handleCancel = async () => {
    try {
      await api.cancelDownload(model.id);
      onAction();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  const handleDeleteCache = async () => {
    try {
      await api.deleteModelCache(model.id);
      onAction();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  const handleDelete = async () => {
    try {
      await api.deleteModel(model.id);
      onAction();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  return (
    <div className="flex items-center gap-3 rounded bg-neutral-800 px-3 py-2">
      <div className="flex-1 min-w-0">
        <div className="truncate text-sm">{model.filename}</div>
        <div className="truncate text-xs text-neutral-500">{model.repoId}</div>
      </div>
      <span className="shrink-0 text-xs text-neutral-400">{model.status}</span>
      {model.status === "downloading" && model.downloadProgress != null && (
        <div className="w-20 shrink-0">
          <div className="h-1.5 overflow-hidden rounded bg-neutral-700">
            <div
              className="h-full bg-blue-500 transition-all"
              style={{ width: `${(model.downloadProgress * 100).toFixed(0)}%` }}
            />
          </div>
        </div>
      )}
      <div className="flex shrink-0 gap-1">
        {model.status === "not_downloaded" && (
          <button onClick={handleDownload} className="rounded bg-blue-600 px-2 py-1 text-xs hover:bg-blue-700">
            Download
          </button>
        )}
        {model.status === "downloading" && (
          <button onClick={handleCancel} className="rounded bg-yellow-600 px-2 py-1 text-xs hover:bg-yellow-700">
            Cancel
          </button>
        )}
        {model.status === "ready" && (
          <button onClick={handleDeleteCache} className="rounded bg-neutral-600 px-2 py-1 text-xs hover:bg-neutral-700">
            Delete Cache
          </button>
        )}
        {!model.builtin && (
          <button onClick={handleDelete} className="rounded bg-red-700 px-2 py-1 text-xs hover:bg-red-800">
            Remove
          </button>
        )}
      </div>
    </div>
  );
}

export default function ModelsTab() {
  const queryClient = useQueryClient();
  const { data: models } = useQuery({
    queryKey: ["models"],
    queryFn: api.listModels,
    refetchInterval: 5000,
  });

  const streamRef = useRef<EventStream | null>(null);

  useEffect(() => {
    const es = new EventStream();
    streamRef.current = es;
    es.onEvent = (event: ServerEvent) => {
      if (
        event.type === "model_download_progress" ||
        event.type === "model_download_complete" ||
        event.type === "model_download_error" ||
        event.type === "model_download_cancelled"
      ) {
        queryClient.invalidateQueries({ queryKey: ["models"] });
      }
    };
    es.connect();
    return () => es.disconnect();
  }, [queryClient]);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["models"] });

  const grouped = STAGE_ORDER.map((stage) => ({
    stage,
    models: (models ?? []).filter((m) => m.stage === stage),
  })).filter((g) => g.models.length > 0);

  return (
    <div className="space-y-6">
      {grouped.map(({ stage, models: stageModels }) => (
        <div key={stage}>
          <h3 className="mb-2 text-sm font-semibold uppercase text-neutral-400">
            {stage}
          </h3>
          <div className="space-y-1">
            {stageModels.map((m) => (
              <ModelRow key={m.id} model={m} onAction={refresh} />
            ))}
          </div>
        </div>
      ))}
      {!models && (
        <p className="text-sm text-neutral-500">Loading models...</p>
      )}
    </div>
  );
}
```

- [ ] **Step 3: Update SettingsView with tabs**

```tsx
// neko-web/src/views/SettingsView.tsx
import { useState } from "react";
import ServerTab from "../components/settings/ServerTab";
import ModelsTab from "../components/settings/ModelsTab";

const TABS = ["Server", "Models"] as const;

export default function SettingsView() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Server");

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mb-6 flex gap-4 border-b border-neutral-700">
        {TABS.map((t) => (
          <button
            key={t}
            className={`pb-2 text-sm ${
              tab === t
                ? "border-b-2 border-blue-500 text-white"
                : "text-neutral-400 hover:text-neutral-200"
            }`}
            onClick={() => setTab(t)}
          >
            {t}
          </button>
        ))}
      </div>
      {tab === "Server" && <ServerTab />}
      {tab === "Models" && <ModelsTab />}
    </div>
  );
}
```

- [ ] **Step 4: Verify in browser**

Run: `cd neko-web && npm run dev` (plus `cd neko-server && python -m neko.main` in another terminal)
Navigate to /settings. Server tab shows URL and token fields. Models tab shows models grouped by stage with download/delete buttons. Test Connection button triggers health check.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/components/settings/ neko-web/src/views/SettingsView.tsx
git commit -m "Add settings view with server config and model management"
```

---

### Task 9: Library View

**Files:**
- Create: `neko-web/src/components/library/SeriesList.tsx`
- Create: `neko-web/src/components/library/ChapterList.tsx`
- Create: `neko-web/src/components/library/PageGrid.tsx`
- Create: `neko-web/src/components/library/LibraryDialogs.tsx`
- Update: `neko-web/src/views/LibraryView.tsx`

- [ ] **Step 1: Create LibraryDialogs**

```tsx
// neko-web/src/components/library/LibraryDialogs.tsx
import { useState } from "react";

interface DialogProps {
  open: boolean;
  onClose: () => void;
}

function DialogShell({ open, onClose, children }: DialogProps & { children: React.ReactNode }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div className="w-96 rounded-lg bg-neutral-800 p-6 shadow-xl" onClick={(e) => e.stopPropagation()}>
        {children}
      </div>
    </div>
  );
}

export function CreateSeriesDialog({
  open,
  onClose,
  onSubmit,
}: DialogProps & { onSubmit: (name: string, author?: string) => void }) {
  const [name, setName] = useState("");
  const [author, setAuthor] = useState("");

  const handleSubmit = () => {
    if (!name.trim()) return;
    onSubmit(name.trim(), author.trim() || undefined);
    setName("");
    setAuthor("");
    onClose();
  };

  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-4 text-lg font-semibold">New Series</h2>
      <input
        className="mb-3 w-full rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        placeholder="Series name"
        value={name}
        onChange={(e) => setName(e.target.value)}
        autoFocus
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
      />
      <input
        className="mb-4 w-full rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        placeholder="Author (optional)"
        value={author}
        onChange={(e) => setAuthor(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
      />
      <div className="flex justify-end gap-2">
        <button onClick={onClose} className="rounded px-3 py-1.5 text-sm text-neutral-400 hover:text-white">
          Cancel
        </button>
        <button onClick={handleSubmit} className="rounded bg-blue-600 px-3 py-1.5 text-sm hover:bg-blue-700">
          Create
        </button>
      </div>
    </DialogShell>
  );
}

export function CreateChapterDialog({
  open,
  onClose,
  onSubmit,
}: DialogProps & { onSubmit: (number: number, title?: string) => void }) {
  const [number, setNumber] = useState("1");
  const [title, setTitle] = useState("");

  const handleSubmit = () => {
    const num = parseFloat(number);
    if (isNaN(num)) return;
    onSubmit(num, title.trim() || undefined);
    setNumber("1");
    setTitle("");
    onClose();
  };

  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-4 text-lg font-semibold">New Chapter</h2>
      <input
        className="mb-3 w-full rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        placeholder="Chapter number"
        type="number"
        step="0.5"
        value={number}
        onChange={(e) => setNumber(e.target.value)}
        autoFocus
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
      />
      <input
        className="mb-4 w-full rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        placeholder="Title (optional)"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
      />
      <div className="flex justify-end gap-2">
        <button onClick={onClose} className="rounded px-3 py-1.5 text-sm text-neutral-400 hover:text-white">
          Cancel
        </button>
        <button onClick={handleSubmit} className="rounded bg-blue-600 px-3 py-1.5 text-sm hover:bg-blue-700">
          Create
        </button>
      </div>
    </DialogShell>
  );
}

export function ConfirmDialog({
  open,
  onClose,
  onConfirm,
  message,
}: DialogProps & { onConfirm: () => void; message: string }) {
  return (
    <DialogShell open={open} onClose={onClose}>
      <p className="mb-4 text-sm">{message}</p>
      <div className="flex justify-end gap-2">
        <button onClick={onClose} className="rounded px-3 py-1.5 text-sm text-neutral-400 hover:text-white">
          Cancel
        </button>
        <button onClick={() => { onConfirm(); onClose(); }} className="rounded bg-red-600 px-3 py-1.5 text-sm hover:bg-red-700">
          Delete
        </button>
      </div>
    </DialogShell>
  );
}
```

- [ ] **Step 2: Create SeriesList**

```tsx
// neko-web/src/components/library/SeriesList.tsx
import { useEffect, useState } from "react";
import { libraryDb, type Series } from "../../db/libraryDb";

interface Props {
  selectedId: string | null;
  onSelect: (id: string) => void;
  onAdd: () => void;
  onDelete: (id: string) => void;
}

export default function SeriesList({ selectedId, onSelect, onAdd, onDelete }: Props) {
  const [series, setSeries] = useState<Series[]>([]);

  const refresh = async () => {
    const db = await libraryDb();
    setSeries(await db.getAll("series"));
  };

  useEffect(() => { refresh(); }, []);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-neutral-700 p-3">
        <span className="text-xs font-semibold uppercase text-neutral-400">Series</span>
        <button onClick={onAdd} className="text-lg leading-none text-neutral-400 hover:text-white">+</button>
      </div>
      <div className="flex-1 overflow-y-auto">
        {series.map((s) => (
          <div
            key={s.id}
            className={`flex cursor-pointer items-center justify-between px-3 py-2 text-sm ${
              selectedId === s.id ? "bg-neutral-700" : "hover:bg-neutral-800"
            }`}
            onClick={() => onSelect(s.id)}
            onContextMenu={(e) => {
              e.preventDefault();
              if (confirm(`Delete "${s.name}"?`)) onDelete(s.id);
            }}
          >
            <span className="truncate">{s.name}</span>
            {s.author && <span className="ml-2 shrink-0 text-xs text-neutral-500">{s.author}</span>}
          </div>
        ))}
      </div>
    </div>
  );
}
```

- [ ] **Step 3: Create ChapterList**

```tsx
// neko-web/src/components/library/ChapterList.tsx
import { useEffect, useState } from "react";
import { libraryDb, type Chapter } from "../../db/libraryDb";

interface Props {
  seriesId: string;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onAdd: () => void;
  onDelete: (id: string) => void;
}

export default function ChapterList({ seriesId, selectedId, onSelect, onAdd, onDelete }: Props) {
  const [chapters, setChapters] = useState<Chapter[]>([]);

  useEffect(() => {
    (async () => {
      const db = await libraryDb();
      const all = await db.getAllFromIndex("chapters", "by-series", seriesId);
      setChapters(all.sort((a, b) => a.number - b.number));
    })();
  }, [seriesId]);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-neutral-700 p-3">
        <span className="text-xs font-semibold uppercase text-neutral-400">Chapters</span>
        <button onClick={onAdd} className="text-lg leading-none text-neutral-400 hover:text-white">+</button>
      </div>
      <div className="flex-1 overflow-y-auto">
        {chapters.map((ch) => (
          <div
            key={ch.id}
            className={`flex cursor-pointer items-center justify-between px-3 py-2 text-sm ${
              selectedId === ch.id ? "bg-neutral-700" : "hover:bg-neutral-800"
            }`}
            onClick={() => onSelect(ch.id)}
            onContextMenu={(e) => {
              e.preventDefault();
              if (confirm(`Delete Chapter ${ch.number}?`)) onDelete(ch.id);
            }}
          >
            <span>Ch. {ch.number}</span>
            {ch.title && <span className="ml-2 truncate text-xs text-neutral-500">{ch.title}</span>}
            <span className="ml-auto shrink-0 text-xs text-neutral-500">{ch.pageIds.length}p</span>
          </div>
        ))}
      </div>
    </div>
  );
}
```

- [ ] **Step 4: Create PageGrid**

```tsx
// neko-web/src/components/library/PageGrid.tsx
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../../api/client";
import { libraryDb, type LibraryPage, type Chapter } from "../../db/libraryDb";
import { useToastStore } from "../../stores/toastStore";

interface Props {
  chapterId: string;
  seriesId: string;
}

function makeThumbnail(file: File): Promise<Blob> {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement("canvas");
      const scale = 200 / img.width;
      canvas.width = 200;
      canvas.height = img.height * scale;
      canvas.getContext("2d")!.drawImage(img, 0, 0, canvas.width, canvas.height);
      canvas.toBlob((b) => resolve(b!), "image/jpeg", 0.7);
    };
    img.src = URL.createObjectURL(file);
  });
}

export default function PageGrid({ chapterId, seriesId }: Props) {
  const [pages, setPages] = useState<LibraryPage[]>([]);
  const [thumbUrls, setThumbUrls] = useState<Record<string, string>>({});
  const navigate = useNavigate();
  const toast = useToastStore((s) => s.show);

  const refresh = useCallback(async () => {
    const db = await libraryDb();
    const all = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    setPages(all.sort((a, b) => a.sortOrder - b.sortOrder));
    const urls: Record<string, string> = {};
    for (const p of all) {
      if (p.thumbnailBlob) urls[p.id] = URL.createObjectURL(p.thumbnailBlob);
    }
    setThumbUrls(urls);
  }, [chapterId]);

  useEffect(() => { refresh(); }, [refresh]);

  const handleDrop = useCallback(async (e: React.DragEvent) => {
    e.preventDefault();
    const files = Array.from(e.dataTransfer.files).filter((f) =>
      f.type.startsWith("image/"),
    );
    if (files.length === 0) return;

    const db = await libraryDb();
    const chapter = await db.get("chapters", chapterId);
    if (!chapter) return;

    for (let i = 0; i < files.length; i++) {
      try {
        const result = await api.uploadPage(files[i]);
        const thumb = await makeThumbnail(files[i]);
        const pageRecord: LibraryPage = {
          id: crypto.randomUUID(),
          chapterId,
          serverPageId: result.pageId,
          originalBlob: files[i],
          thumbnailBlob: thumb,
          sortOrder: chapter.pageIds.length + i,
        };
        await db.put("pages", pageRecord);
        chapter.pageIds.push(result.pageId);
      } catch (err) {
        toast((err as Error).message, "error");
      }
    }
    chapter.updatedAt = new Date();
    await db.put("chapters", chapter);
    refresh();
  }, [chapterId, toast, refresh]);

  const handleFileInput = useCallback(async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files) return;
    const dt = new DataTransfer();
    for (const f of files) dt.items.add(f);
    const fakeEvent = { preventDefault: () => {}, dataTransfer: dt } as unknown as React.DragEvent;
    await handleDrop(fakeEvent);
    e.target.value = "";
  }, [handleDrop]);

  return (
    <div
      className="h-full overflow-y-auto p-4"
      onDragOver={(e) => e.preventDefault()}
      onDrop={handleDrop}
    >
      <div className="mb-3 flex items-center gap-2">
        <label className="cursor-pointer rounded bg-blue-600 px-3 py-1.5 text-sm hover:bg-blue-700">
          Upload Pages
          <input type="file" accept="image/*" multiple className="hidden" onChange={handleFileInput} />
        </label>
      </div>
      {pages.length === 0 ? (
        <p className="mt-12 text-center text-sm text-neutral-500">
          Drop images here or click Upload
        </p>
      ) : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(140px,1fr))] gap-3">
          {pages.map((p) => (
            <div
              key={p.id}
              className="cursor-pointer overflow-hidden rounded bg-neutral-800 hover:ring-2 hover:ring-blue-500"
              onClick={() => navigate(`/workspace/${p.serverPageId}`)}
            >
              {thumbUrls[p.id] ? (
                <img src={thumbUrls[p.id]} className="aspect-[3/4] w-full object-cover" />
              ) : (
                <div className="flex aspect-[3/4] items-center justify-center text-xs text-neutral-500">
                  No preview
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 5: Update LibraryView**

```tsx
// neko-web/src/views/LibraryView.tsx
import { useState, useCallback } from "react";
import SeriesList from "../components/library/SeriesList";
import ChapterList from "../components/library/ChapterList";
import PageGrid from "../components/library/PageGrid";
import { CreateSeriesDialog, CreateChapterDialog } from "../components/library/LibraryDialogs";
import { libraryDb, type Series, type Chapter } from "../db/libraryDb";

export default function LibraryView() {
  const [selectedSeries, setSelectedSeries] = useState<string | null>(null);
  const [selectedChapter, setSelectedChapter] = useState<string | null>(null);
  const [showNewSeries, setShowNewSeries] = useState(false);
  const [showNewChapter, setShowNewChapter] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  const refresh = useCallback(() => setRefreshKey((k) => k + 1), []);

  const handleCreateSeries = async (name: string, author?: string) => {
    const db = await libraryDb();
    const series: Series = {
      id: crypto.randomUUID(),
      name,
      author,
      sourceLanguage: "ja",
      targetLanguage: "en",
      createdAt: new Date(),
      updatedAt: new Date(),
    };
    await db.put("series", series);
    setSelectedSeries(series.id);
    refresh();
  };

  const handleDeleteSeries = async (id: string) => {
    const db = await libraryDb();
    const chapters = await db.getAllFromIndex("chapters", "by-series", id);
    const tx = db.transaction(["series", "chapters", "pages"], "readwrite");
    for (const ch of chapters) {
      const pages = await db.getAllFromIndex("pages", "by-chapter", ch.id);
      for (const p of pages) await tx.objectStore("pages").delete(p.id);
      await tx.objectStore("chapters").delete(ch.id);
    }
    await tx.objectStore("series").delete(id);
    await tx.done;
    if (selectedSeries === id) { setSelectedSeries(null); setSelectedChapter(null); }
    refresh();
  };

  const handleCreateChapter = async (number: number, title?: string) => {
    if (!selectedSeries) return;
    const db = await libraryDb();
    const chapter: Chapter = {
      id: crypto.randomUUID(),
      seriesId: selectedSeries,
      number,
      title,
      pageIds: [],
      createdAt: new Date(),
      updatedAt: new Date(),
    };
    await db.put("chapters", chapter);
    setSelectedChapter(chapter.id);
    refresh();
  };

  const handleDeleteChapter = async (id: string) => {
    const db = await libraryDb();
    const tx = db.transaction(["chapters", "pages"], "readwrite");
    const pages = await db.getAllFromIndex("pages", "by-chapter", id);
    for (const p of pages) await tx.objectStore("pages").delete(p.id);
    await tx.objectStore("chapters").delete(id);
    await tx.done;
    if (selectedChapter === id) setSelectedChapter(null);
    refresh();
  };

  return (
    <div className="flex h-full" key={refreshKey}>
      <div className="w-52 shrink-0 border-r border-neutral-700">
        <SeriesList
          selectedId={selectedSeries}
          onSelect={(id) => { setSelectedSeries(id); setSelectedChapter(null); }}
          onAdd={() => setShowNewSeries(true)}
          onDelete={handleDeleteSeries}
        />
      </div>
      {selectedSeries && (
        <div className="w-48 shrink-0 border-r border-neutral-700">
          <ChapterList
            seriesId={selectedSeries}
            selectedId={selectedChapter}
            onSelect={setSelectedChapter}
            onAdd={() => setShowNewChapter(true)}
            onDelete={handleDeleteChapter}
          />
        </div>
      )}
      <div className="flex-1">
        {selectedChapter ? (
          <PageGrid chapterId={selectedChapter} seriesId={selectedSeries!} />
        ) : (
          <div className="flex h-full items-center justify-center text-sm text-neutral-500">
            {selectedSeries ? "Select a chapter" : "Select or create a series"}
          </div>
        )}
      </div>

      <CreateSeriesDialog open={showNewSeries} onClose={() => setShowNewSeries(false)} onSubmit={handleCreateSeries} />
      <CreateChapterDialog open={showNewChapter} onClose={() => setShowNewChapter(false)} onSubmit={handleCreateChapter} />
    </div>
  );
}
```

- [ ] **Step 6: Verify in browser**

Run: `cd neko-web && npm run dev`
Library shows series sidebar, chapters panel, and page grid. Create a series, add a chapter, upload images (drag-and-drop and file picker). Click a page to navigate to workspace.

- [ ] **Step 7: Commit**

```bash
git add neko-web/src/components/library/ neko-web/src/views/LibraryView.tsx
git commit -m "Add library view with series, chapters, page grid, and upload"
```

---

### Task 10: Workspace Layout, Pipeline Toolbar & Page Sidebar

**Files:**
- Create: `neko-web/src/components/workspace/PageListSidebar.tsx`
- Create: `neko-web/src/components/workspace/PipelineToolbar.tsx`
- Update: `neko-web/src/views/WorkspaceView.tsx`

- [ ] **Step 1: Create PageListSidebar**

```tsx
// neko-web/src/components/workspace/PageListSidebar.tsx
import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { libraryDb, type LibraryPage } from "../../db/libraryDb";

interface Props {
  currentPageId: string;
  chapterId: string | null;
}

export default function PageListSidebar({ currentPageId, chapterId }: Props) {
  const [pages, setPages] = useState<LibraryPage[]>([]);
  const [thumbUrls, setThumbUrls] = useState<Record<string, string>>({});
  const navigate = useNavigate();

  useEffect(() => {
    if (!chapterId) return;
    (async () => {
      const db = await libraryDb();
      const all = await db.getAllFromIndex("pages", "by-chapter", chapterId);
      setPages(all.sort((a, b) => a.sortOrder - b.sortOrder));
      const urls: Record<string, string> = {};
      for (const p of all) {
        if (p.thumbnailBlob) urls[p.id] = URL.createObjectURL(p.thumbnailBlob);
      }
      setThumbUrls(urls);
    })();
  }, [chapterId]);

  if (!chapterId) return null;

  return (
    <div className="flex h-full w-32 shrink-0 flex-col border-r border-neutral-700 overflow-y-auto">
      {pages.map((p) => (
        <div
          key={p.id}
          className={`cursor-pointer border-b border-neutral-800 p-1 ${
            p.serverPageId === currentPageId ? "bg-neutral-700" : "hover:bg-neutral-800"
          }`}
          onClick={() => navigate(`/workspace/${p.serverPageId}`)}
        >
          {thumbUrls[p.id] ? (
            <img src={thumbUrls[p.id]} className="aspect-[3/4] w-full object-cover rounded" />
          ) : (
            <div className="flex aspect-[3/4] items-center justify-center text-xs text-neutral-600">
              {p.sortOrder + 1}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
```

- [ ] **Step 2: Create PipelineToolbar**

```tsx
// neko-web/src/components/workspace/PipelineToolbar.tsx
import { useCallback } from "react";
import { api } from "../../api/client";
import { usePipelineStore } from "../../stores/pipelineStore";
import { useToastStore } from "../../stores/toastStore";
import { PIPELINE_STAGES, STAGE_DEPENDENCIES, type PipelineStage } from "../../api/types";

interface Props {
  pageId: string;
}

const STAGE_COLORS: Record<PipelineStage, string> = {
  detect: "bg-purple-600 hover:bg-purple-700",
  ocr: "bg-sky-600 hover:bg-sky-700",
  translate: "bg-emerald-600 hover:bg-emerald-700",
  inpaint: "bg-amber-600 hover:bg-amber-700",
  render: "bg-rose-600 hover:bg-rose-700",
};

const stageFns: Record<PipelineStage, (id: string) => ReturnType<typeof api.detect>> = {
  detect: api.detect,
  ocr: api.ocr,
  translate: api.translate,
  inpaint: api.inpaint,
  render: api.render,
};

export default function PipelineToolbar({ pageId }: Props) {
  const completed = usePipelineStore((s) => s.completedStages);
  const running = usePipelineStore((s) => s.runningStage);
  const loadingModel = usePipelineStore((s) => s.loadingModel);
  const error = usePipelineStore((s) => s.error);
  const { startStage, completeStage, setLoadingModel, setError } = usePipelineStore();
  const toast = useToastStore((s) => s.show);

  const runStage = useCallback(async (stage: PipelineStage) => {
    startStage(stage);
    try {
      const result = await stageFns[stage](pageId);
      if (result.loading) {
        setLoadingModel(result.model);
        return;
      }
      completeStage(stage);
    } catch (err) {
      setError((err as Error).message);
      toast((err as Error).message, "error");
    }
  }, [pageId, startStage, completeStage, setLoadingModel, setError, toast]);

  const runAll = useCallback(async () => {
    startStage("detect");
    try {
      const result = await api.runAll(pageId);
      usePipelineStore.getState().setCompletedStages(result.completedStages);
      usePipelineStore.getState().startStage(null as unknown as PipelineStage);
    } catch (err) {
      setError((err as Error).message);
      toast((err as Error).message, "error");
    }
  }, [pageId, startStage, setError, toast]);

  const handleExport = useCallback(async () => {
    try {
      const blob = await api.getArtifactBlob(pageId, "render");
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${pageId}-render.png`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast((err as Error).message, "error");
    }
  }, [pageId, toast]);

  const canRun = (stage: PipelineStage): boolean => {
    if (running) return false;
    const dep = STAGE_DEPENDENCIES[stage];
    return dep === null || completed.has(dep);
  };

  return (
    <div className="flex items-center gap-2 border-b border-neutral-700 bg-neutral-900 px-4 py-2">
      {PIPELINE_STAGES.map((stage) => {
        const isCompleted = completed.has(stage);
        const isRunning = running === stage;
        const isLoading = isRunning && loadingModel != null;

        return (
          <button
            key={stage}
            disabled={!canRun(stage) && !isRunning}
            onClick={() => runStage(stage)}
            className={`rounded px-3 py-1.5 text-xs font-medium transition-colors ${
              isRunning
                ? STAGE_COLORS[stage]
                : isCompleted
                  ? "bg-neutral-700 text-neutral-400"
                  : "bg-neutral-800 hover:bg-neutral-700"
            } disabled:cursor-not-allowed disabled:opacity-40`}
          >
            {isLoading
              ? `Loading ${loadingModel}...`
              : isRunning
                ? `${stage}...`
                : isCompleted
                  ? `${stage} ✓`
                  : stage}
          </button>
        );
      })}

      <div className="mx-2 h-4 w-px bg-neutral-700" />

      <button
        disabled={!!running}
        onClick={runAll}
        className="rounded bg-blue-600 px-3 py-1.5 text-xs font-medium hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-40"
      >
        Run All
      </button>

      <button
        disabled={!completed.has("render")}
        onClick={handleExport}
        className="rounded bg-neutral-700 px-3 py-1.5 text-xs font-medium hover:bg-neutral-600 disabled:cursor-not-allowed disabled:opacity-40"
      >
        Export PNG
      </button>

      {error && (
        <span className="ml-2 text-xs text-red-400">{error}</span>
      )}
    </div>
  );
}
```

- [ ] **Step 3: Update WorkspaceView**

```tsx
// neko-web/src/views/WorkspaceView.tsx
import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { usePipelineStore } from "../stores/pipelineStore";
import { useWorkspaceStore } from "../stores/workspaceStore";
import { EventStream } from "../api/eventStream";
import type { ServerEvent } from "../api/types";
import PipelineToolbar from "../components/workspace/PipelineToolbar";
import PageListSidebar from "../components/workspace/PageListSidebar";
import { libraryDb } from "../db/libraryDb";

export default function WorkspaceView() {
  const { pageId } = useParams<{ pageId: string }>();
  const [chapterId, setChapterId] = useState<string | null>(null);
  const setPageId = useWorkspaceStore((s) => s.setPageId);
  const setCompletedStages = usePipelineStore((s) => s.setCompletedStages);
  const reset = usePipelineStore((s) => s.reset);

  const { data: pageDetail } = useQuery({
    queryKey: ["page", pageId],
    queryFn: () => api.getPage(pageId!),
    enabled: !!pageId,
  });

  useEffect(() => {
    if (!pageId) return;
    setPageId(pageId);
    return () => { setPageId(null); reset(); };
  }, [pageId, setPageId, reset]);

  useEffect(() => {
    if (pageDetail) setCompletedStages(pageDetail.completedStages);
  }, [pageDetail, setCompletedStages]);

  // Find chapter for page sidebar
  useEffect(() => {
    if (!pageId) return;
    (async () => {
      const db = await libraryDb();
      const allPages = await db.getAll("pages");
      const match = allPages.find((p) => p.serverPageId === pageId);
      if (match) setChapterId(match.chapterId);
    })();
  }, [pageId]);

  // SSE for pipeline events
  useEffect(() => {
    if (!pageId) return;
    const es = new EventStream();
    es.onEvent = (event: ServerEvent) => {
      if (event.type === "stage_completed" && "pageId" in event && event.pageId === pageId) {
        usePipelineStore.getState().completeStage(event.stage as any);
      }
      if (event.type === "model_loaded") {
        usePipelineStore.getState().setLoadingModel(null);
      }
      if (event.type === "model_load_error") {
        usePipelineStore.getState().setError(`Model load failed: ${event.error}`);
      }
    };
    es.connect(pageId);
    return () => es.disconnect();
  }, [pageId]);

  if (!pageId) return <div className="p-6 text-neutral-500">No page selected</div>;

  return (
    <div className="flex h-full flex-col">
      <PipelineToolbar pageId={pageId} />
      <div className="flex flex-1 overflow-hidden">
        <PageListSidebar currentPageId={pageId} chapterId={chapterId} />
        <div className="flex-1 overflow-hidden bg-neutral-950">
          {/* Canvas goes here in Task 11 */}
          <div className="flex h-full items-center justify-center text-sm text-neutral-500">
            Canvas placeholder
          </div>
        </div>
        <div className="w-64 shrink-0 overflow-y-auto border-l border-neutral-700 p-3">
          {/* Detection tuning panel goes here in Task 12 */}
          <div className="text-xs text-neutral-500">Tuning panel placeholder</div>
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 4: Verify in browser**

Run: `cd neko-web && npm run dev` (plus neko-server)
Navigate to /workspace/some-page-id. Three-panel layout: page sidebar on left, canvas placeholder in center with pipeline toolbar above it, tuning panel on right. Pipeline buttons show correct states.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/components/workspace/PipelineToolbar.tsx neko-web/src/components/workspace/PageListSidebar.tsx neko-web/src/views/WorkspaceView.tsx
git commit -m "Add workspace layout with pipeline toolbar and page sidebar"
```

---

### Task 11: Canvas & Region Overlays

**Files:**
- Create: `neko-web/src/components/workspace/RegionOverlay.tsx`
- Create: `neko-web/src/components/workspace/Canvas.tsx`
- Update: `neko-web/src/views/WorkspaceView.tsx`

- [ ] **Step 1: Create RegionOverlay**

```tsx
// neko-web/src/components/workspace/RegionOverlay.tsx
import { Line, Rect } from "react-konva";
import type { TextRegion, RegionType } from "../../api/types";

const REGION_COLORS: Record<RegionType, string> = {
  bubble: "#3b82f6",
  caption: "#f97316",
  sfx: "#22c55e",
};

interface Props {
  region: TextRegion;
  index: number;
  selected: boolean;
  onSelect: (index: number) => void;
  imageWidth: number;
  imageHeight: number;
}

export default function RegionOverlay({
  region,
  index,
  selected,
  onSelect,
  imageWidth,
  imageHeight,
}: Props) {
  const color = REGION_COLORS[region.regionType] ?? "#888";
  const [x0, y0, x1, y1] = region.boundingBox;

  if (region.contourPoints.length > 2) {
    const points = region.contourPoints.flatMap(([px, py]) => [
      px * imageWidth,
      py * imageHeight,
    ]);
    return (
      <Line
        points={points}
        closed
        stroke={color}
        strokeWidth={selected ? 3 : 1.5}
        dash={region.regionType === "caption" ? [6, 3] : undefined}
        opacity={0.8}
        onClick={() => onSelect(index)}
        onTap={() => onSelect(index)}
        hitStrokeWidth={10}
      />
    );
  }

  return (
    <Rect
      x={x0 * imageWidth}
      y={y0 * imageHeight}
      width={(x1 - x0) * imageWidth}
      height={(y1 - y0) * imageHeight}
      stroke={color}
      strokeWidth={selected ? 3 : 1.5}
      dash={region.regionType === "caption" ? [6, 3] : undefined}
      opacity={0.8}
      onClick={() => onSelect(index)}
      onTap={() => onSelect(index)}
      hitStrokeWidth={10}
    />
  );
}
```

- [ ] **Step 2: Create Canvas**

```tsx
// neko-web/src/components/workspace/Canvas.tsx
import { useCallback, useEffect, useRef, useState } from "react";
import { Stage, Layer, Image as KImage, Rect } from "react-konva";
import type Konva from "konva";
import { useWorkspaceStore } from "../../stores/workspaceStore";
import { usePipelineStore } from "../../stores/pipelineStore";
import { api } from "../../api/client";
import type { TextRegion, DetectionResponse, OcrResponse, TranslationResponse } from "../../api/types";
import RegionOverlay from "./RegionOverlay";

interface Props {
  pageId: string;
  onRegionSelect: (index: number | null, regions: TextRegion[]) => void;
  onRegionsChange: (regions: TextRegion[]) => void;
}

export default function Canvas({ pageId, onRegionSelect, onRegionsChange }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<Konva.Stage>(null);
  const [containerSize, setContainerSize] = useState({ width: 800, height: 600 });
  const [image, setImage] = useState<HTMLImageElement | null>(null);
  const [maskImage, setMaskImage] = useState<HTMLImageElement | null>(null);
  const [renderImage, setRenderImage] = useState<HTMLImageElement | null>(null);
  const [regions, setRegions] = useState<TextRegion[]>([]);
  const [drawStart, setDrawStart] = useState<{ x: number; y: number } | null>(null);
  const [drawRect, setDrawRect] = useState<{ x: number; y: number; w: number; h: number } | null>(null);

  const scale = useWorkspaceStore((s) => s.scale);
  const position = useWorkspaceStore((s) => s.position);
  const selectedIdx = useWorkspaceStore((s) => s.selectedRegionIndex);
  const drawMode = useWorkspaceStore((s) => s.drawMode);
  const showMask = useWorkspaceStore((s) => s.showMask);
  const showOriginal = useWorkspaceStore((s) => s.showOriginal);
  const { setScale, setPosition, selectRegion } = useWorkspaceStore();
  const completed = usePipelineStore((s) => s.completedStages);

  // Resize observer
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => {
      setContainerSize({
        width: entry.contentRect.width,
        height: entry.contentRect.height,
      });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Load original image from IndexedDB (stored during upload in PageGrid)
  useEffect(() => {
    (async () => {
      const db = await (await import("../../db/libraryDb")).libraryDb();
      const allPages = await db.getAll("pages");
      const match = allPages.find((p) => p.serverPageId === pageId);
      if (match?.originalBlob) {
        const img = new window.Image();
        img.src = URL.createObjectURL(match.originalBlob);
        img.onload = () => setImage(img);
      }
    })();
  }, [pageId]);

  // Load artifacts when stages complete
  useEffect(() => {
    if (completed.has("detect")) {
      api.getArtifactJson<DetectionResponse>(pageId, "detect").then((d) => {
        setRegions(d.regions);
        onRegionsChange(d.regions);
      }).catch(() => {});

      // Load mask
      api.getMask(pageId).then((blob) => {
        const img = new window.Image();
        img.src = URL.createObjectURL(blob);
        img.onload = () => setMaskImage(img);
      }).catch(() => {});
    }
    if (completed.has("render")) {
      api.getArtifactBlob(pageId, "render").then((blob) => {
        const img = new window.Image();
        img.src = URL.createObjectURL(blob);
        img.onload = () => setRenderImage(img);
      }).catch(() => {});
    }
  }, [pageId, completed, onRegionsChange]);

  // Fit to viewport
  useEffect(() => {
    if (!image) return;
    const scaleX = containerSize.width / image.width;
    const scaleY = containerSize.height / image.height;
    const fitScale = Math.min(scaleX, scaleY, 1);
    setScale(fitScale);
    setPosition({
      x: (containerSize.width - image.width * fitScale) / 2,
      y: (containerSize.height - image.height * fitScale) / 2,
    });
  }, [image, containerSize, setScale, setPosition]);

  const handleWheel = useCallback((e: Konva.KonvaEventObject<WheelEvent>) => {
    e.evt.preventDefault();
    const stage = stageRef.current;
    if (!stage) return;
    const pointer = stage.getPointerPosition()!;
    const oldScale = scale;
    const newScale = e.evt.deltaY < 0 ? oldScale * 1.1 : oldScale / 1.1;
    const clampedScale = Math.max(0.1, Math.min(5, newScale));
    setScale(clampedScale);
    setPosition({
      x: pointer.x - (pointer.x - position.x) * (clampedScale / oldScale),
      y: pointer.y - (pointer.y - position.y) * (clampedScale / oldScale),
    });
  }, [scale, position, setScale, setPosition]);

  const displayImage = showOriginal ? image : (renderImage ?? image);

  // Draw mode handlers
  const handleMouseDown = useCallback((e: Konva.KonvaEventObject<MouseEvent>) => {
    if (!drawMode || !image) return;
    const stage = stageRef.current!;
    const pos = stage.getPointerPosition()!;
    const imgX = (pos.x - position.x) / scale / image.width;
    const imgY = (pos.y - position.y) / scale / image.height;
    setDrawStart({ x: imgX, y: imgY });
  }, [drawMode, image, position, scale]);

  const handleMouseMove = useCallback((e: Konva.KonvaEventObject<MouseEvent>) => {
    if (!drawStart || !image) return;
    const stage = stageRef.current!;
    const pos = stage.getPointerPosition()!;
    const imgX = (pos.x - position.x) / scale / image.width;
    const imgY = (pos.y - position.y) / scale / image.height;
    setDrawRect({
      x: Math.min(drawStart.x, imgX) * image.width,
      y: Math.min(drawStart.y, imgY) * image.height,
      w: Math.abs(imgX - drawStart.x) * image.width,
      h: Math.abs(imgY - drawStart.y) * image.height,
    });
  }, [drawStart, image, position, scale]);

  const handleMouseUp = useCallback(() => {
    if (!drawStart || !image) { setDrawStart(null); setDrawRect(null); return; }
    const stage = stageRef.current!;
    const pos = stage.getPointerPosition()!;
    const imgX = (pos.x - position.x) / scale / image.width;
    const imgY = (pos.y - position.y) / scale / image.height;

    const x0 = Math.min(drawStart.x, imgX);
    const y0 = Math.min(drawStart.y, imgY);
    const x1 = Math.max(drawStart.x, imgX);
    const y1 = Math.max(drawStart.y, imgY);

    if (x1 - x0 > 0.01 && y1 - y0 > 0.01) {
      const newRegion: TextRegion = {
        boundingBox: [x0, y0, x1, y1],
        contourPoints: [],
        regionType: "bubble",
        blockType: "text",
        confidence: 1.0,
        fontHints: null,
      };
      const updated = [...regions, newRegion];
      setRegions(updated);
      onRegionsChange(updated);
      selectRegion(updated.length - 1);
    }
    setDrawStart(null);
    setDrawRect(null);
  }, [drawStart, image, position, scale, regions, onRegionsChange, selectRegion]);

  return (
    <div ref={containerRef} className="h-full w-full overflow-hidden">
      <Stage
        ref={stageRef}
        width={containerSize.width}
        height={containerSize.height}
        scaleX={scale}
        scaleY={scale}
        x={position.x}
        y={position.y}
        draggable={!drawMode}
        onDragEnd={(e) => setPosition({ x: e.target.x(), y: e.target.y() })}
        onWheel={handleWheel}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
      >
        <Layer>
          {displayImage && <KImage image={displayImage} />}
          {showMask && maskImage && image && (
            <KImage
              image={maskImage}
              width={image.width}
              height={image.height}
              opacity={0.3}
              globalCompositeOperation="source-atop"
            />
          )}
        </Layer>
        <Layer>
          {image && regions.map((r, i) => (
            <RegionOverlay
              key={i}
              region={r}
              index={i}
              selected={selectedIdx === i}
              onSelect={(idx) => { selectRegion(idx); onRegionSelect(idx, regions); }}
              imageWidth={image.width}
              imageHeight={image.height}
            />
          ))}
          {drawRect && (
            <Rect
              x={drawRect.x}
              y={drawRect.y}
              width={drawRect.w}
              height={drawRect.h}
              stroke="#3b82f6"
              strokeWidth={2}
              dash={[4, 4]}
            />
          )}
        </Layer>
      </Stage>
    </div>
  );
}
```

- [ ] **Step 3: Update WorkspaceView to integrate Canvas**

In `neko-web/src/views/WorkspaceView.tsx`, replace the canvas placeholder `<div>` with:

```tsx
import Canvas from "../components/workspace/Canvas";
import type { TextRegion } from "../api/types";
// ... add state for regions
const [regions, setRegions] = useState<TextRegion[]>([]);

// In the render, replace the canvas placeholder:
<Canvas
  pageId={pageId}
  onRegionSelect={(idx) => useWorkspaceStore.getState().selectRegion(idx)}
  onRegionsChange={setRegions}
/>
```

Add toolbar buttons for draw mode, mask toggle, and original/processed toggle above the canvas area (inside the center panel):

```tsx
<div className="flex items-center gap-2 border-b border-neutral-800 bg-neutral-900 px-3 py-1">
  <button
    className={`rounded px-2 py-1 text-xs ${drawMode ? "bg-blue-600" : "bg-neutral-700 hover:bg-neutral-600"}`}
    onClick={toggleDrawMode}
  >
    Draw
  </button>
  <button
    className={`rounded px-2 py-1 text-xs ${showMask ? "bg-red-600" : "bg-neutral-700 hover:bg-neutral-600"}`}
    onClick={toggleMask}
  >
    Mask
  </button>
  <button
    className={`rounded px-2 py-1 text-xs ${showOriginal ? "bg-neutral-700" : "bg-green-600"}`}
    onClick={toggleOriginal}
  >
    {showOriginal ? "Original" : "Processed"}
  </button>
  <button
    className="rounded bg-neutral-700 px-2 py-1 text-xs hover:bg-neutral-600"
    onClick={resetView}
  >
    Reset Zoom
  </button>
</div>
```

Pull the needed store actions with `useWorkspaceStore`.

- [ ] **Step 4: Verify in browser**

Run: `cd neko-web && npm run dev`
Open a workspace page. Canvas shows the image (if page has been processed). Scroll to zoom, drag to pan. Click regions to select them (highlighted). Toggle draw mode, drag to create a new region rectangle. Toggle mask and original/processed views.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/components/workspace/Canvas.tsx neko-web/src/components/workspace/RegionOverlay.tsx neko-web/src/views/WorkspaceView.tsx
git commit -m "Add canvas with zoom, pan, region overlays, and draw mode"
```

---

### Task 12: Region Editor, Detection Tuning & Draw Mode

**Files:**
- Create: `neko-web/src/components/workspace/RegionEditor.tsx`
- Create: `neko-web/src/components/workspace/DetectionTuningPanel.tsx`
- Update: `neko-web/src/views/WorkspaceView.tsx`

- [ ] **Step 1: Create DetectionTuningPanel**

```tsx
// neko-web/src/components/workspace/DetectionTuningPanel.tsx
import { useState } from "react";
import type { TextRegion, RegionType } from "../../api/types";

interface Props {
  regions: TextRegion[];
  onFilter: (filtered: TextRegion[]) => void;
}

export default function DetectionTuningPanel({ regions, onFilter }: Props) {
  const [showBubble, setShowBubble] = useState(true);
  const [showCaption, setShowCaption] = useState(true);
  const [showSfx, setShowSfx] = useState(true);
  const [minConfidence, setMinConfidence] = useState(0);

  const applyFilter = (
    bubble: boolean,
    caption: boolean,
    sfx: boolean,
    conf: number,
  ) => {
    const typeFilter: Set<RegionType> = new Set();
    if (bubble) typeFilter.add("bubble");
    if (caption) typeFilter.add("caption");
    if (sfx) typeFilter.add("sfx");
    onFilter(
      regions.filter(
        (r) => typeFilter.has(r.regionType) && r.confidence >= conf,
      ),
    );
  };

  const toggle = (type: RegionType) => {
    const newBubble = type === "bubble" ? !showBubble : showBubble;
    const newCaption = type === "caption" ? !showCaption : showCaption;
    const newSfx = type === "sfx" ? !showSfx : showSfx;
    if (type === "bubble") setShowBubble(newBubble);
    if (type === "caption") setShowCaption(newCaption);
    if (type === "sfx") setShowSfx(newSfx);
    applyFilter(newBubble, newCaption, newSfx, minConfidence);
  };

  return (
    <div className="space-y-4">
      <h3 className="text-xs font-semibold uppercase text-neutral-400">
        Region Filters
      </h3>
      <div className="space-y-2">
        {([
          { type: "bubble" as const, label: "Bubbles", color: "bg-blue-500", on: showBubble },
          { type: "caption" as const, label: "Captions", color: "bg-orange-500", on: showCaption },
          { type: "sfx" as const, label: "SFX", color: "bg-green-500", on: showSfx },
        ]).map(({ type, label, color, on }) => (
          <label key={type} className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={on}
              onChange={() => toggle(type)}
              className="accent-blue-500"
            />
            <span className={`h-2 w-2 rounded-full ${color}`} />
            {label}
            <span className="ml-auto text-xs text-neutral-500">
              {regions.filter((r) => r.regionType === type).length}
            </span>
          </label>
        ))}
      </div>
      <div>
        <label className="mb-1 block text-xs text-neutral-400">
          Min Confidence: {(minConfidence * 100).toFixed(0)}%
        </label>
        <input
          type="range"
          min={0}
          max={1}
          step={0.05}
          value={minConfidence}
          onChange={(e) => {
            const val = parseFloat(e.target.value);
            setMinConfidence(val);
            applyFilter(showBubble, showCaption, showSfx, val);
          }}
          className="w-full accent-blue-500"
        />
      </div>
      <div className="text-xs text-neutral-500">
        {regions.length} total regions
      </div>
    </div>
  );
}
```

- [ ] **Step 2: Create RegionEditor**

```tsx
// neko-web/src/components/workspace/RegionEditor.tsx
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { useToastStore } from "../../stores/toastStore";
import type {
  TextRegion,
  RecognizedText,
  TranslatedText,
  OcrResponse,
  TranslationResponse,
  RegionType,
} from "../../api/types";
import { usePipelineStore } from "../../stores/pipelineStore";

interface Props {
  pageId: string;
  regionIndex: number;
  regions: TextRegion[];
  onRegionsChange: (regions: TextRegion[]) => void;
  onClose: () => void;
}

export default function RegionEditor({
  pageId,
  regionIndex,
  regions,
  onRegionsChange,
  onClose,
}: Props) {
  const region = regions[regionIndex];
  const completed = usePipelineStore((s) => s.completedStages);
  const toast = useToastStore((s) => s.show);

  const [ocrTexts, setOcrTexts] = useState<RecognizedText[]>([]);
  const [translations, setTranslations] = useState<TranslatedText[]>([]);
  const [editedOcr, setEditedOcr] = useState("");
  const [editedTranslation, setEditedTranslation] = useState("");
  const [editedType, setEditedType] = useState<RegionType>(region.regionType);

  useEffect(() => {
    if (completed.has("ocr")) {
      api.getArtifactJson<OcrResponse>(pageId, "ocr").then((d) => {
        setOcrTexts(d.texts);
        if (d.texts[regionIndex]) setEditedOcr(d.texts[regionIndex].text);
      }).catch(() => {});
    }
    if (completed.has("translate")) {
      api.getArtifactJson<TranslationResponse>(pageId, "translate").then((d) => {
        setTranslations(d.translations);
        if (d.translations[regionIndex]) {
          setEditedTranslation(d.translations[regionIndex].translatedText);
        }
      }).catch(() => {});
    }
  }, [pageId, regionIndex, completed]);

  useEffect(() => {
    setEditedType(region.regionType);
  }, [region.regionType]);

  const handleTypeChange = (type: RegionType) => {
    setEditedType(type);
    const updated = [...regions];
    updated[regionIndex] = { ...region, regionType: type };
    onRegionsChange(updated);
  };

  const handleDelete = () => {
    const updated = regions.filter((_, i) => i !== regionIndex);
    onRegionsChange(updated);
    onClose();
  };

  const handleSave = async () => {
    try {
      await api.updateRegions(pageId, regions);
      toast("Regions saved", "success");
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  if (!region) return null;

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-semibold uppercase text-neutral-400">
          Region {regionIndex + 1}
        </h3>
        <button onClick={onClose} className="text-neutral-500 hover:text-white">x</button>
      </div>

      <div>
        <label className="mb-1 block text-xs text-neutral-400">Type</label>
        <select
          value={editedType}
          onChange={(e) => handleTypeChange(e.target.value as RegionType)}
          className="w-full rounded bg-neutral-700 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        >
          <option value="bubble">Bubble</option>
          <option value="caption">Caption</option>
          <option value="sfx">SFX</option>
        </select>
      </div>

      <div>
        <label className="mb-1 block text-xs text-neutral-400">
          Confidence: {(region.confidence * 100).toFixed(0)}%
        </label>
      </div>

      {completed.has("ocr") && (
        <div>
          <label className="mb-1 block text-xs text-neutral-400">OCR Text</label>
          <textarea
            value={editedOcr}
            onChange={(e) => setEditedOcr(e.target.value)}
            rows={3}
            className="w-full rounded bg-neutral-700 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
          />
        </div>
      )}

      {completed.has("translate") && (
        <div>
          <label className="mb-1 block text-xs text-neutral-400">Translation</label>
          <textarea
            value={editedTranslation}
            onChange={(e) => setEditedTranslation(e.target.value)}
            rows={3}
            className="w-full rounded bg-neutral-700 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
          />
        </div>
      )}

      {region.fontHints && (
        <div className="space-y-1 text-xs text-neutral-400">
          <div>Font size: {region.fontHints.fontSize.toFixed(1)}</div>
          <div>Direction: {region.fontHints.direction}</div>
          <div>
            Color: rgb({region.fontHints.textColor.join(", ")})
          </div>
        </div>
      )}

      <div className="flex gap-2 pt-2">
        <button
          onClick={handleSave}
          className="rounded bg-blue-600 px-3 py-1.5 text-xs hover:bg-blue-700"
        >
          Save Regions
        </button>
        <button
          onClick={handleDelete}
          className="rounded bg-red-700 px-3 py-1.5 text-xs hover:bg-red-800"
        >
          Delete
        </button>
      </div>
    </div>
  );
}
```

- [ ] **Step 3: Update WorkspaceView to integrate editor and tuning panel**

Replace the tuning panel placeholder in `neko-web/src/views/WorkspaceView.tsx` with:

```tsx
import DetectionTuningPanel from "../components/workspace/DetectionTuningPanel";
import RegionEditor from "../components/workspace/RegionEditor";

// Add to the right panel div:
{selectedIdx != null ? (
  <RegionEditor
    pageId={pageId}
    regionIndex={selectedIdx}
    regions={regions}
    onRegionsChange={(updated) => {
      setRegions(updated);
      // Trigger canvas refresh
    }}
    onClose={() => selectRegion(null)}
  />
) : (
  <DetectionTuningPanel
    regions={regions}
    onFilter={(filtered) => {
      // Apply filter to displayed regions
      setFilteredRegions(filtered);
    }}
  />
)}
```

Add state for `filteredRegions` and pass to Canvas. The Canvas should accept an optional `filteredRegions` prop to control which regions are displayed.

- [ ] **Step 4: Verify in browser**

Run: `cd neko-web && npm run dev` (plus neko-server)
Full workflow test:
1. Create a series and chapter in Library
2. Upload an image
3. Click the page to open Workspace
4. Run Detect — regions appear on canvas, tuning panel shows counts and filters
5. Filter by type and confidence slider — regions show/hide
6. Click a region — right panel switches to RegionEditor with type, OCR text, translation
7. Run OCR — text appears in editor
8. Run Translate — translation appears in editor
9. Edit translation text, click Save Regions
10. Toggle draw mode, draw a new region, verify it appears
11. Toggle mask overlay, toggle original/processed
12. Run All, verify all stages complete
13. Export PNG

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/components/workspace/RegionEditor.tsx neko-web/src/components/workspace/DetectionTuningPanel.tsx neko-web/src/views/WorkspaceView.tsx
git commit -m "Add region editor, detection tuning panel, complete workspace"
```

- [ ] **Step 6: Run full test suite**

Run: `cd neko-web && npx vitest run`
Expected: All tests pass

Run: `cd neko-web && npx tsc --noEmit`
Expected: No type errors

- [ ] **Step 7: Final commit with any fixes**

```bash
git add -A neko-web/
git commit -m "Fix any remaining type or test issues"
```
