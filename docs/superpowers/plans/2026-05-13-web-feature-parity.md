# Web Feature Parity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close five feature gaps between the macOS client and neko-web: custom model registration, translation API key management, on-connect reconciliation, artifact recovery, and CBZ/PDF chapter export.

**Architecture:** Each feature is self-contained. Features 1-2 are settings-panel additions (new UI components + API wiring). Features 3-4 are a single reconciliation hook integrated into the existing SSE lifecycle. Feature 5 is a new export dialog with two npm dependencies (jszip, jspdf).

**Tech Stack:** React 19, TypeScript, Zustand, TanStack React Query, Vitest, JSZip, jsPDF

---

## File Map

```
neko-web/src/
  api/
    client.ts                       MODIFY: add getSecrets, updateSecrets
    types.ts                        MODIFY: add SecretsResponse, SecretsUpdate
  components/
    settings/
      ModelsTab.tsx                  MODIFY: add "Add Model" button + AddModelDialog
      TranslationTab.tsx             CREATE: API key management UI
    workspace/
      PipelineToolbar.tsx            MODIFY: add "Export Chapter" button
      ExportDialog.tsx               CREATE: chapter export with page selection + format
  hooks/
    useReconciliation.ts             CREATE: on-connect sync logic
  views/
    SettingsView.tsx                  MODIFY: add "Translation" tab
    WorkspaceView.tsx                MODIFY: wire useReconciliation into SSE effect

  api/__tests__/
    client.test.ts                   MODIFY: add secrets endpoint tests
  components/settings/__tests__/
    AddModelDialog.test.tsx           CREATE: unit tests for add-model dialog
    TranslationTab.test.tsx           CREATE: unit tests for translation tab
  hooks/__tests__/
    useReconciliation.test.ts         CREATE: unit tests for reconciliation hook
  components/workspace/__tests__/
    ExportDialog.test.tsx             CREATE: unit tests for export dialog

package.json                          MODIFY: + jszip, jspdf, @types/jspdf
```

---

### Task 1: API — Secrets Endpoints

**Files:**
- Modify: `neko-web/src/api/types.ts`
- Modify: `neko-web/src/api/client.ts`
- Modify: `neko-web/src/api/__tests__/client.test.ts`

- [ ] **Step 1: Add types for secrets**

In `neko-web/src/api/types.ts`, append after the `AddModelRequest` interface:

```typescript
export interface SecretsResponse {
  deeplApiKey: boolean;
  googleApiKey: boolean;
}

export interface SecretsUpdate {
  deeplApiKey?: string;
  googleApiKey?: string;
}
```

- [ ] **Step 2: Add API methods for secrets**

In `neko-web/src/api/client.ts`, add the import of the new types to line 1's import:

```typescript
import type {
  HealthResponse, PageUploadResponse, PageDetailResponse, PageSaveResponse,
  DetectionResponse, OcrResponse, TranslationResponse, ArtifactResponse,
  RunAllResponse, StageResult, ConfigResponse, ProviderInfo, ModelInfo,
  AddModelRequest, SecretsResponse, SecretsUpdate,
} from "./types";
```

Add two methods at the end of the `api` object (before the closing `}`):

```typescript
  getSecrets: () => apiFetch<SecretsResponse>("/config/secrets", { method: "GET" }),
  updateSecrets: (body: SecretsUpdate) => apiJson<SecretsResponse>("/config/secrets", "PUT", body),
```

- [ ] **Step 3: Write tests for secrets endpoints**

Append to `neko-web/src/api/__tests__/client.test.ts`:

```typescript
describe("api.getSecrets", () => {
  it("returns boolean key status", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ deepl_api_key: true, google_api_key: false }),
    });
    const result = await api.getSecrets();
    expect(result).toEqual({ deeplApiKey: true, googleApiKey: false });
  });
});

describe("api.updateSecrets", () => {
  it("sends key update and returns new status", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ deepl_api_key: true, google_api_key: true }),
    });
    const result = await api.updateSecrets({ googleApiKey: "key123" });
    expect(result).toEqual({ deeplApiKey: true, googleApiKey: true });
    const [, opts] = mockFetch.mock.calls[0];
    expect(opts.method).toBe("PUT");
    const body = JSON.parse(opts.body);
    expect(body.google_api_key).toBe("key123");
  });

  it("clears a key by sending empty string", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ deepl_api_key: false, google_api_key: true }),
    });
    await api.updateSecrets({ deeplApiKey: "" });
    const [, opts] = mockFetch.mock.calls[0];
    const body = JSON.parse(opts.body);
    expect(body.deepl_api_key).toBe("");
  });
});
```

- [ ] **Step 4: Run tests**

Run: `cd neko-web && npx vitest run src/api/__tests__/client.test.ts`
Expected: All tests PASS including the new secrets tests.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/api/types.ts neko-web/src/api/client.ts neko-web/src/api/__tests__/client.test.ts
git commit -m "feat(web): add secrets API endpoints for translation key management"
```

---

### Task 2: Add Custom HF Model Dialog

**Files:**
- Modify: `neko-web/src/components/settings/ModelsTab.tsx`
- Create: `neko-web/src/components/settings/__tests__/AddModelDialog.test.tsx`

- [ ] **Step 1: Write the test**

Create `neko-web/src/components/settings/__tests__/AddModelDialog.test.tsx`:

```typescript
import { describe, it, expect, vi, beforeEach } from "vitest";

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import ModelsTab from "../ModelsTab";

function Wrapper({ children }: { children: React.ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  mockFetch.mockReset();
  localStorage.clear();
  // Default: listModels returns empty
  mockFetch.mockResolvedValue({
    ok: true,
    status: 200,
    json: async () => [],
  });
});

describe("Add Model Dialog", () => {
  it("opens dialog when Add Model button is clicked", () => {
    render(<ModelsTab />, { wrapper: Wrapper });
    fireEvent.click(screen.getByText("Add Model"));
    expect(screen.getByPlaceholderText("org/model-name")).toBeInTheDocument();
  });

  it("disables submit when fields are empty", () => {
    render(<ModelsTab />, { wrapper: Wrapper });
    fireEvent.click(screen.getByText("Add Model"));
    expect(screen.getByText("Add")).toBeDisabled();
  });

  it("calls addModel API on submit", async () => {
    render(<ModelsTab />, { wrapper: Wrapper });
    fireEvent.click(screen.getByText("Add Model"));

    fireEvent.change(screen.getByPlaceholderText("org/model-name"), { target: { value: "my-org/model" } });
    fireEvent.change(screen.getByPlaceholderText("model.onnx"), { target: { value: "weights.onnx" } });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "detect" } });

    // Mock the addModel call
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 201,
      json: async () => ({ id: "new-1", repo_id: "my-org/model", filename: "weights.onnx", stage: "detect", builtin: false, status: "not_downloaded", download_progress: null, extra_files: [] }),
    });

    fireEvent.click(screen.getByText("Add"));

    await waitFor(() => {
      expect(mockFetch).toHaveBeenCalledWith(
        "/api/config/models",
        expect.objectContaining({ method: "POST" }),
      );
    });
  });
});
```

- [ ] **Step 2: Install test dependency if missing**

Run: `cd neko-web && npm ls @testing-library/react 2>&1 || npm install -D @testing-library/react @testing-library/jest-dom`

- [ ] **Step 3: Implement the Add Model dialog in ModelsTab**

Replace `neko-web/src/components/settings/ModelsTab.tsx` with:

```typescript
import { useEffect, useRef, useState } from "react";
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
          <button onClick={handleDownload} className="rounded bg-blue-600 px-2 py-1 text-xs hover:bg-blue-700">Download</button>
        )}
        {model.status === "downloading" && (
          <button onClick={handleCancel} className="rounded bg-yellow-600 px-2 py-1 text-xs hover:bg-yellow-700">Cancel</button>
        )}
        {model.status === "ready" && (
          <button onClick={handleDeleteCache} className="rounded bg-neutral-600 px-2 py-1 text-xs hover:bg-neutral-700">Delete Cache</button>
        )}
        {!model.builtin && (
          <button onClick={handleDelete} className="rounded bg-red-700 px-2 py-1 text-xs hover:bg-red-800">Remove</button>
        )}
      </div>
    </div>
  );
}

function AddModelDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [repoId, setRepoId] = useState("");
  const [filename, setFilename] = useState("");
  const [stage, setStage] = useState("detect");
  const toast = useToastStore((s) => s.show);
  const queryClient = useQueryClient();

  if (!open) return null;

  const canSubmit = repoId.trim() !== "" && filename.trim() !== "";

  const handleSubmit = async () => {
    try {
      await api.addModel({ repoId: repoId.trim(), filename: filename.trim(), stage });
      queryClient.invalidateQueries({ queryKey: ["models"] });
      toast("Model added", "success");
      setRepoId("");
      setFilename("");
      setStage("detect");
      onClose();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div className="w-96 rounded-lg bg-neutral-800 p-6 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <h2 className="mb-4 text-sm font-semibold">Add HuggingFace Model</h2>
        <div className="space-y-3">
          <input
            className="w-full rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
            placeholder="org/model-name"
            value={repoId}
            onChange={(e) => setRepoId(e.target.value)}
          />
          <input
            className="w-full rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
            placeholder="model.onnx"
            value={filename}
            onChange={(e) => setFilename(e.target.value)}
          />
          <select
            className="w-full rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
            value={stage}
            onChange={(e) => setStage(e.target.value)}
          >
            {STAGE_ORDER.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <button onClick={onClose} className="rounded bg-neutral-600 px-3 py-1.5 text-xs hover:bg-neutral-700">Cancel</button>
          <button disabled={!canSubmit} onClick={handleSubmit}
            className="rounded bg-blue-600 px-3 py-1.5 text-xs hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-40">
            Add
          </button>
        </div>
      </div>
    </div>
  );
}

export default function ModelsTab() {
  const queryClient = useQueryClient();
  const [showAddDialog, setShowAddDialog] = useState(false);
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
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold text-neutral-300">Registered Models</h2>
        <button onClick={() => setShowAddDialog(true)}
          className="rounded bg-blue-600 px-3 py-1.5 text-xs font-medium hover:bg-blue-700">
          Add Model
        </button>
      </div>
      {grouped.map(({ stage, models: stageModels }) => (
        <div key={stage}>
          <h3 className="mb-2 text-sm font-semibold uppercase text-neutral-400">{stage}</h3>
          <div className="space-y-1">
            {stageModels.map((m) => (
              <ModelRow key={m.id} model={m} onAction={refresh} />
            ))}
          </div>
        </div>
      ))}
      {!models && <p className="text-sm text-neutral-500">Loading models...</p>}
      <AddModelDialog open={showAddDialog} onClose={() => setShowAddDialog(false)} />
    </div>
  );
}
```

- [ ] **Step 4: Run tests**

Run: `cd neko-web && npx vitest run src/components/settings/__tests__/AddModelDialog.test.tsx`
Expected: All 3 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/components/settings/ModelsTab.tsx neko-web/src/components/settings/__tests__/AddModelDialog.test.tsx
git commit -m "feat(web): add custom HuggingFace model registration dialog"
```

---

### Task 3: Translation API Keys Tab

**Files:**
- Create: `neko-web/src/components/settings/TranslationTab.tsx`
- Modify: `neko-web/src/views/SettingsView.tsx`
- Create: `neko-web/src/components/settings/__tests__/TranslationTab.test.tsx`

- [ ] **Step 1: Write the test**

Create `neko-web/src/components/settings/__tests__/TranslationTab.test.tsx`:

```typescript
import { describe, it, expect, vi, beforeEach } from "vitest";

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import TranslationTab from "../TranslationTab";

function Wrapper({ children }: { children: React.ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  mockFetch.mockReset();
  localStorage.clear();
});

describe("TranslationTab", () => {
  it("shows Set badge when key is configured", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ deepl_api_key: true, google_api_key: false }),
    });
    render(<TranslationTab />, { wrapper: Wrapper });
    await waitFor(() => {
      expect(screen.getByText("Set")).toBeInTheDocument();
      expect(screen.getByText("Not set")).toBeInTheDocument();
    });
  });

  it("calls updateSecrets with key on save", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ deepl_api_key: false, google_api_key: false }),
    });
    render(<TranslationTab />, { wrapper: Wrapper });

    await waitFor(() => screen.getByPlaceholderText("DeepL API key"));

    fireEvent.change(screen.getByPlaceholderText("DeepL API key"), { target: { value: "my-key" } });

    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ deepl_api_key: true, google_api_key: false }),
    });

    fireEvent.click(screen.getAllByText("Save")[0]);

    await waitFor(() => {
      const calls = mockFetch.mock.calls;
      const putCall = calls.find(([, opts]) => opts?.method === "PUT");
      expect(putCall).toBeDefined();
      const body = JSON.parse(putCall![1].body);
      expect(body.deepl_api_key).toBe("my-key");
    });
  });

  it("calls updateSecrets with empty string on clear", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ deepl_api_key: true, google_api_key: false }),
    });
    render(<TranslationTab />, { wrapper: Wrapper });

    await waitFor(() => screen.getByText("Set"));

    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ deepl_api_key: false, google_api_key: false }),
    });

    fireEvent.click(screen.getAllByText("Clear")[0]);

    await waitFor(() => {
      const calls = mockFetch.mock.calls;
      const putCall = calls.find(([, opts]) => opts?.method === "PUT");
      expect(putCall).toBeDefined();
      const body = JSON.parse(putCall![1].body);
      expect(body.deepl_api_key).toBe("");
    });
  });
});
```

- [ ] **Step 2: Create TranslationTab component**

Create `neko-web/src/components/settings/TranslationTab.tsx`:

```typescript
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useToastStore } from "../../stores/toastStore";

function KeySection({
  label,
  placeholder,
  isSet,
  onSave,
  onClear,
}: {
  label: string;
  placeholder: string;
  isSet: boolean;
  onSave: (key: string) => Promise<void>;
  onClear: () => Promise<void>;
}) {
  const [value, setValue] = useState("");

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <span className="text-sm font-medium">{label}</span>
        <span className={`rounded px-2 py-0.5 text-xs ${isSet ? "bg-green-900 text-green-300" : "bg-neutral-700 text-neutral-400"}`}>
          {isSet ? "Set" : "Not set"}
        </span>
      </div>
      <div className="flex gap-2">
        <input
          type="password"
          className="flex-1 rounded bg-neutral-700 px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
          placeholder={placeholder}
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <button
          onClick={async () => { await onSave(value); setValue(""); }}
          disabled={!value.trim()}
          className="rounded bg-blue-600 px-3 py-1.5 text-xs hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Save
        </button>
        <button
          onClick={onClear}
          disabled={!isSet}
          className="rounded bg-neutral-600 px-3 py-1.5 text-xs hover:bg-neutral-700 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Clear
        </button>
      </div>
    </div>
  );
}

export default function TranslationTab() {
  const queryClient = useQueryClient();
  const toast = useToastStore((s) => s.show);
  const { data: secrets } = useQuery({
    queryKey: ["secrets"],
    queryFn: api.getSecrets,
  });

  const save = async (field: "deeplApiKey" | "googleApiKey", value: string) => {
    try {
      await api.updateSecrets({ [field]: value });
      queryClient.invalidateQueries({ queryKey: ["secrets"] });
      toast("API key updated", "success");
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  const clear = async (field: "deeplApiKey" | "googleApiKey") => {
    try {
      await api.updateSecrets({ [field]: "" });
      queryClient.invalidateQueries({ queryKey: ["secrets"] });
      toast("API key cleared", "success");
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };

  if (!secrets) return <p className="text-sm text-neutral-500">Loading...</p>;

  return (
    <div className="max-w-md space-y-6">
      <KeySection
        label="DeepL"
        placeholder="DeepL API key"
        isSet={secrets.deeplApiKey}
        onSave={(key) => save("deeplApiKey", key)}
        onClear={() => clear("deeplApiKey")}
      />
      <KeySection
        label="Google Translate"
        placeholder="Google Translate API key"
        isSet={secrets.googleApiKey}
        onSave={(key) => save("googleApiKey", key)}
        onClear={() => clear("googleApiKey")}
      />
    </div>
  );
}
```

- [ ] **Step 3: Add Translation tab to SettingsView**

Replace `neko-web/src/views/SettingsView.tsx`:

```typescript
import { useState } from "react";
import ServerTab from "../components/settings/ServerTab";
import ModelsTab from "../components/settings/ModelsTab";
import TranslationTab from "../components/settings/TranslationTab";

const TABS = ["Server", "Models", "Translation"] as const;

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
      {tab === "Translation" && <TranslationTab />}
    </div>
  );
}
```

- [ ] **Step 4: Run tests**

Run: `cd neko-web && npx vitest run src/components/settings/__tests__/TranslationTab.test.tsx`
Expected: All 3 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/components/settings/TranslationTab.tsx neko-web/src/views/SettingsView.tsx neko-web/src/components/settings/__tests__/TranslationTab.test.tsx
git commit -m "feat(web): add translation API key management tab in settings"
```

---

### Task 4: On-Connect Reconciliation + Artifact Recovery

**Files:**
- Create: `neko-web/src/hooks/useReconciliation.ts`
- Modify: `neko-web/src/views/WorkspaceView.tsx`
- Create: `neko-web/src/hooks/__tests__/useReconciliation.test.ts`

- [ ] **Step 1: Write the test**

Create `neko-web/src/hooks/__tests__/useReconciliation.test.ts`:

```typescript
import { describe, it, expect, vi, beforeEach } from "vitest";

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

import { usePipelineStore } from "../../stores/pipelineStore";
import { reconcile } from "../useReconciliation";

beforeEach(() => {
  mockFetch.mockReset();
  localStorage.clear();
  usePipelineStore.getState().reset();
});

describe("reconcile", () => {
  it("updates completed stages when server has more than client", async () => {
    usePipelineStore.getState().setCompletedStages(["detect"]);

    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ page_id: "p1", created_at: "2025-01-01", completed_stages: ["detect", "ocr", "translate"] }),
    });

    const result = await reconcile("p1");
    expect(result.recovered).toBe(2);
    const stages = usePipelineStore.getState().completedStages;
    expect(stages.has("ocr")).toBe(true);
    expect(stages.has("translate")).toBe(true);
  });

  it("returns 0 recovered when client is already in sync", async () => {
    usePipelineStore.getState().setCompletedStages(["detect", "ocr"]);

    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ page_id: "p1", created_at: "2025-01-01", completed_stages: ["detect", "ocr"] }),
    });

    const result = await reconcile("p1");
    expect(result.recovered).toBe(0);
  });

  it("returns 0 recovered on fetch failure", async () => {
    mockFetch.mockRejectedValueOnce(new Error("network error"));

    const result = await reconcile("p1");
    expect(result.recovered).toBe(0);
  });
});
```

- [ ] **Step 2: Implement the reconciliation logic**

Create `neko-web/src/hooks/useReconciliation.ts`:

```typescript
import { useCallback } from "react";
import { api } from "../api/client";
import { usePipelineStore } from "../stores/pipelineStore";
import { useToastStore } from "../stores/toastStore";
import type { PipelineStage } from "../api/types";

export interface ReconcileResult {
  recovered: number;
}

export async function reconcile(pageId: string): Promise<ReconcileResult> {
  try {
    const detail = await api.getPage(pageId);
    const serverStages = new Set(detail.completedStages as PipelineStage[]);
    const clientStages = usePipelineStore.getState().completedStages;

    let recovered = 0;
    for (const stage of serverStages) {
      if (!clientStages.has(stage)) recovered++;
    }

    if (recovered > 0) {
      usePipelineStore.getState().setCompletedStages(detail.completedStages);
    }

    return { recovered };
  } catch {
    return { recovered: 0 };
  }
}

export function useReconciliation(pageId: string | undefined) {
  const toast = useToastStore((s) => s.show);

  const onReconnected = useCallback(async () => {
    if (!pageId) return;
    const result = await reconcile(pageId);
    if (result.recovered > 0) {
      toast(`Synced ${result.recovered} stage(s) from server`, "info");
    }
  }, [pageId, toast]);

  return { onReconnected };
}
```

- [ ] **Step 3: Wire into WorkspaceView**

In `neko-web/src/views/WorkspaceView.tsx`, add the import after the existing imports:

```typescript
import { useReconciliation } from "../hooks/useReconciliation";
```

Inside the component, after the `retryStageRef.current = retryStage;` line, add:

```typescript
const { onReconnected } = useReconciliation(pageId);
```

In the SSE `useEffect` (the one that creates an `EventStream` and sets `es.onEvent`), add this line after `es.onEvent = ...` and before `es.connect()`:

```typescript
    es.onConnected = () => { onReconnected(); };
```

Update the dependency array of that `useEffect` to include `onReconnected`:

```typescript
  }, [pageId, onReconnected]);
```

- [ ] **Step 4: Run tests**

Run: `cd neko-web && npx vitest run src/hooks/__tests__/useReconciliation.test.ts`
Expected: All 3 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/hooks/useReconciliation.ts neko-web/src/hooks/__tests__/useReconciliation.test.ts neko-web/src/views/WorkspaceView.tsx
git commit -m "feat(web): add on-connect reconciliation to sync pipeline state from server"
```

---

### Task 5: CBZ/PDF Export — Install Dependencies

**Files:**
- Modify: `neko-web/package.json`

- [ ] **Step 1: Install jszip and jspdf**

Run: `cd neko-web && npm install jszip jspdf`

- [ ] **Step 2: Verify installation**

Run: `cd neko-web && node -e "require.resolve('jszip'); require.resolve('jspdf'); console.log('ok')"`
Expected: Prints "ok".

- [ ] **Step 3: Commit**

```bash
git add neko-web/package.json neko-web/package-lock.json
git commit -m "deps(web): add jszip and jspdf for chapter export"
```

---

### Task 6: CBZ/PDF Export — ExportDialog Component

**Files:**
- Create: `neko-web/src/components/workspace/ExportDialog.tsx`
- Modify: `neko-web/src/components/workspace/PipelineToolbar.tsx`
- Create: `neko-web/src/components/workspace/__tests__/ExportDialog.test.tsx`

- [ ] **Step 1: Write the test**

Create `neko-web/src/components/workspace/__tests__/ExportDialog.test.tsx`:

```typescript
import { describe, it, expect, vi, beforeEach } from "vitest";

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import ExportDialog from "../ExportDialog";

beforeEach(() => {
  mockFetch.mockReset();
  localStorage.clear();
});

const mockPages = [
  { serverPageId: "p1", sortOrder: 0, completedStages: ["detect", "ocr", "translate", "inpaint", "render"] },
  { serverPageId: "p2", sortOrder: 1, completedStages: ["detect", "ocr"] },
  { serverPageId: "p3", sortOrder: 2, completedStages: ["detect", "ocr", "translate", "inpaint", "render"] },
];

describe("ExportDialog", () => {
  it("shows page checkboxes and disables unrendered pages", () => {
    render(
      <ExportDialog
        open={true}
        onClose={() => {}}
        pages={mockPages}
        seriesName="My Series"
        chapterNumber={1}
      />
    );
    const checkboxes = screen.getAllByRole("checkbox");
    expect(checkboxes).toHaveLength(3);
    expect(checkboxes[0]).toBeChecked();
    expect(checkboxes[1]).toBeDisabled();
    expect(checkboxes[2]).toBeChecked();
  });

  it("disables export button when no pages selected", () => {
    render(
      <ExportDialog
        open={true}
        onClose={() => {}}
        pages={[{ serverPageId: "p1", sortOrder: 0, completedStages: ["detect"] }]}
        seriesName="My Series"
        chapterNumber={1}
      />
    );
    expect(screen.getByText("Export")).toBeDisabled();
  });

  it("renders format selector with CBZ and PDF options", () => {
    render(
      <ExportDialog
        open={true}
        onClose={() => {}}
        pages={mockPages}
        seriesName="My Series"
        chapterNumber={1}
      />
    );
    expect(screen.getByLabelText("CBZ")).toBeInTheDocument();
    expect(screen.getByLabelText("PDF")).toBeInTheDocument();
  });

  it("does not render when open is false", () => {
    const { container } = render(
      <ExportDialog
        open={false}
        onClose={() => {}}
        pages={mockPages}
        seriesName="My Series"
        chapterNumber={1}
      />
    );
    expect(container.innerHTML).toBe("");
  });
});
```

- [ ] **Step 2: Implement ExportDialog**

Create `neko-web/src/components/workspace/ExportDialog.tsx`:

```typescript
import { useState, useCallback } from "react";
import JSZip from "jszip";
import { jsPDF } from "jspdf";
import { api } from "../../api/client";
import { useToastStore } from "../../stores/toastStore";

export interface ExportPage {
  serverPageId: string;
  sortOrder: number;
  completedStages: string[];
}

interface Props {
  open: boolean;
  onClose: () => void;
  pages: ExportPage[];
  seriesName: string;
  chapterNumber: number;
}

function triggerDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export default function ExportDialog({ open, onClose, pages, seriesName, chapterNumber }: Props) {
  const [format, setFormat] = useState<"cbz" | "pdf">("cbz");
  const [selected, setSelected] = useState<Set<string>>(() => {
    const rendered = pages.filter((p) => p.completedStages.includes("render"));
    return new Set(rendered.map((p) => p.serverPageId));
  });
  const [exporting, setExporting] = useState(false);
  const [progress, setProgress] = useState({ current: 0, total: 0 });
  const toast = useToastStore((s) => s.show);

  const toggle = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleAll = () => {
    const rendered = pages.filter((p) => p.completedStages.includes("render"));
    if (selected.size === rendered.length) {
      setSelected(new Set());
    } else {
      setSelected(new Set(rendered.map((p) => p.serverPageId)));
    }
  };

  const filename = `${seriesName}-Ch${chapterNumber}.${format}`;

  const handleExport = useCallback(async () => {
    const sorted = pages
      .filter((p) => selected.has(p.serverPageId))
      .sort((a, b) => a.sortOrder - b.sortOrder);

    setExporting(true);
    setProgress({ current: 0, total: sorted.length });

    const blobs: Blob[] = [];
    for (let i = 0; i < sorted.length; i++) {
      setProgress({ current: i + 1, total: sorted.length });
      try {
        const blob = await api.getArtifactBlob(sorted[i].serverPageId, "render");
        blobs.push(blob);
      } catch (err) {
        toast(`Skipped page ${i + 1}: ${(err as Error).message}`, "error");
        blobs.push(new Blob());
      }
    }

    try {
      if (format === "cbz") {
        const zip = new JSZip();
        for (let i = 0; i < blobs.length; i++) {
          if (blobs[i].size > 0) {
            zip.file(`${String(i + 1).padStart(3, "0")}.png`, blobs[i]);
          }
        }
        const cbzBlob = await zip.generateAsync({ type: "blob" });
        triggerDownload(cbzBlob, filename);
      } else {
        const pdf = new jsPDF({ unit: "px", orientation: "portrait" });
        let first = true;
        for (const blob of blobs) {
          if (blob.size === 0) continue;
          const url = URL.createObjectURL(blob);
          const img = await loadImage(url);
          URL.revokeObjectURL(url);

          if (!first) pdf.addPage([img.width, img.height]);
          else pdf.internal.pageSize.width = img.width;
          if (first) pdf.internal.pageSize.height = img.height;
          first = false;

          pdf.addImage(img, "PNG", 0, 0, img.width, img.height);
        }
        const pdfBlob = pdf.output("blob");
        triggerDownload(pdfBlob, filename);
      }
      toast(`Exported ${filename}`, "success");
      onClose();
    } catch (err) {
      toast(`Export failed: ${(err as Error).message}`, "error");
    } finally {
      setExporting(false);
    }
  }, [selected, pages, format, filename, toast, onClose]);

  if (!open) return null;

  const renderedCount = pages.filter((p) => p.completedStages.includes("render")).length;

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div className="w-[28rem] rounded-lg bg-neutral-800 p-6 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <h2 className="mb-4 text-sm font-semibold">Export Chapter</h2>

        <div className="mb-4 flex items-center gap-4">
          <label className="flex items-center gap-1 text-sm">
            <input type="radio" name="format" value="cbz" checked={format === "cbz"} onChange={() => setFormat("cbz")} />
            CBZ
          </label>
          <label className="flex items-center gap-1 text-sm">
            <input type="radio" name="format" value="pdf" checked={format === "pdf"} onChange={() => setFormat("pdf")} />
            PDF
          </label>
        </div>

        <div className="mb-2 flex items-center justify-between">
          <span className="text-xs text-neutral-400">{selected.size} of {renderedCount} pages selected</span>
          <button onClick={toggleAll} className="text-xs text-blue-400 hover:text-blue-300">
            {selected.size === renderedCount ? "Deselect all" : "Select all"}
          </button>
        </div>

        <div className="max-h-48 space-y-1 overflow-y-auto rounded bg-neutral-900 p-2">
          {pages.sort((a, b) => a.sortOrder - b.sortOrder).map((page, idx) => {
            const rendered = page.completedStages.includes("render");
            return (
              <label key={page.serverPageId} className={`flex items-center gap-2 rounded px-2 py-1 text-sm ${rendered ? "hover:bg-neutral-800" : "opacity-40"}`}>
                <input
                  type="checkbox"
                  checked={selected.has(page.serverPageId)}
                  disabled={!rendered}
                  onChange={() => toggle(page.serverPageId)}
                />
                <span>Page {idx + 1}</span>
                {!rendered && <span className="text-xs text-neutral-500">(not rendered)</span>}
              </label>
            );
          })}
        </div>

        {exporting && (
          <div className="mt-3">
            <div className="h-1.5 overflow-hidden rounded bg-neutral-700">
              <div className="h-full bg-blue-500 transition-all" style={{ width: `${(progress.current / progress.total) * 100}%` }} />
            </div>
            <p className="mt-1 text-xs text-neutral-400">Fetching page {progress.current} of {progress.total}...</p>
          </div>
        )}

        <div className="mt-4 flex justify-end gap-2">
          <button onClick={onClose} className="rounded bg-neutral-600 px-3 py-1.5 text-xs hover:bg-neutral-700">Cancel</button>
          <button
            disabled={selected.size === 0 || exporting}
            onClick={handleExport}
            className="rounded bg-blue-600 px-3 py-1.5 text-xs hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Export
          </button>
        </div>
      </div>
    </div>
  );
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = src;
  });
}
```

- [ ] **Step 3: Add Export Chapter button to PipelineToolbar**

In `neko-web/src/components/workspace/PipelineToolbar.tsx`:

Add to the Props interface:

```typescript
interface Props {
  pageId: string;
  chapterId: string | null;
}
```

Add imports at the top:

```typescript
import { useState, useCallback, useEffect } from "react";
import ExportDialog, { type ExportPage } from "./ExportDialog";
import { libraryDb } from "../../db/libraryDb";
import type { Series, Chapter } from "../../db/libraryDb";
```

Inside the component, after the existing `handleExport` callback, add:

```typescript
  const [showExportDialog, setShowExportDialog] = useState(false);
  const [exportPages, setExportPages] = useState<ExportPage[]>([]);
  const [seriesName, setSeriesName] = useState("");
  const [chapterNumber, setChapterNumber] = useState(0);

  useEffect(() => {
    if (!chapterId) return;
    (async () => {
      const db = await libraryDb();
      const chapter = await db.get("chapters", chapterId);
      if (!chapter) return;
      const series = await db.get("series", chapter.seriesId);
      setSeriesName(series?.name ?? "export");
      setChapterNumber(chapter.number);

      const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
      const details = await Promise.all(
        pages.map(async (p) => {
          try {
            const detail = await api.getPage(p.serverPageId);
            return { serverPageId: p.serverPageId, sortOrder: p.sortOrder, completedStages: detail.completedStages };
          } catch {
            return { serverPageId: p.serverPageId, sortOrder: p.sortOrder, completedStages: [] as string[] };
          }
        })
      );
      setExportPages(details);
    })();
  }, [chapterId, showExportDialog]);
```

Add the Export Chapter button after the Export PNG button in the JSX:

```tsx
      <button disabled={!chapterId} onClick={() => setShowExportDialog(true)}
        className="rounded bg-neutral-700 px-3 py-1.5 text-xs font-medium hover:bg-neutral-600 disabled:cursor-not-allowed disabled:opacity-40">
        Export Chapter
      </button>

      {showExportDialog && (
        <ExportDialog
          open={showExportDialog}
          onClose={() => setShowExportDialog(false)}
          pages={exportPages}
          seriesName={seriesName}
          chapterNumber={chapterNumber}
        />
      )}
```

Update the component signature to accept `chapterId`:

```typescript
export default function PipelineToolbar({ pageId, chapterId }: Props) {
```

- [ ] **Step 4: Pass chapterId from WorkspaceView to PipelineToolbar**

In `neko-web/src/views/WorkspaceView.tsx`, update the PipelineToolbar usage:

```tsx
<PipelineToolbar pageId={pageId} chapterId={chapterId} />
```

- [ ] **Step 5: Run tests**

Run: `cd neko-web && npx vitest run src/components/workspace/__tests__/ExportDialog.test.tsx`
Expected: All 4 tests PASS.

- [ ] **Step 6: Commit**

```bash
git add neko-web/src/components/workspace/ExportDialog.tsx neko-web/src/components/workspace/PipelineToolbar.tsx neko-web/src/views/WorkspaceView.tsx neko-web/src/components/workspace/__tests__/ExportDialog.test.tsx
git commit -m "feat(web): add CBZ/PDF chapter export dialog"
```

---

### Task 7: Final Integration Test

**Files:** None created — verification only.

- [ ] **Step 1: Run full test suite**

Run: `cd neko-web && npx vitest run`
Expected: All tests PASS (existing + new).

- [ ] **Step 2: Type check**

Run: `cd neko-web && npx tsc -b`
Expected: No type errors.

- [ ] **Step 3: Lint**

Run: `cd neko-web && npx eslint .`
Expected: No errors (warnings acceptable).

- [ ] **Step 4: Dev server smoke test**

Run: `cd neko-web && npm run dev`
Manually verify:
- Settings > Models tab has "Add Model" button, dialog opens
- Settings > Translation tab shows key status and save/clear works
- Workspace SSE reconnects and syncs (disconnect server briefly, reconnect)
- Export Chapter button opens dialog with page list
- CBZ download produces a valid zip with PNGs

- [ ] **Step 5: Final commit if any lint/type fixes needed**

```bash
git add -A
git commit -m "fix(web): address lint and type errors from feature parity changes"
```
