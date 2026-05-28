# NEKO

**Translate Japanese manga pages, end to end.** Upload a page; NEKO detects the
text bubbles, OCRs the Japanese, translates it to English, erases the original
text from the artwork, and renders the translation back into the cleaned
bubbles — then hands you a canvas editor to fix anything before you export.

```
detect ──▶ ocr ──▶ translate ──▶ inpaint ──▶ render
 bubbles   日本語      English     erase text   draw translation
```

---

## What's in the box

| Component | Stack | Role |
|---|---|---|
| **`neko-server/`** | Python · FastAPI · PyTorch / ONNX | The ML pipeline + per-page session state. Source of truth. |
| **`neko-web/`** | React 19 · TypeScript · Vite · Konva | The web client: library, pipeline controls, and the editing canvas. |
| **`NEKO/`** | SwiftUI (macOS) | A native desktop client. *Not covered here.* |
| **`docs/`** | Markdown | Design docs — start with the [SDD](docs/SDD.md) and the [code reference](docs/codebase-reference-webui-server.md). |

The server and web client talk over HTTP (`/api/*`) plus Server-Sent Events for
live pipeline progress. The server owns page sessions and the ML stages; the web
client owns the library hierarchy (series → chapter → pages), stored in the
browser's IndexedDB.

```
┌──────────────────────┐   HTTP /api/*  +  SSE /api/events   ┌──────────────────────┐
│  neko-web  (:5173)   │ ───────────────────────────────────▶│  neko-server (:8080) │
│  React + Konva       │ ◀───────────────────────────────────│  FastAPI + ML        │
└──────────────────────┘                                     └──────────────────────┘
```

---

## Quickstart

### Prerequisites
- **Python 3.11** (the server pins `3.11.x`)
- **Node 18+** and npm (for the web client)
- macOS / Linux / Windows. On Apple Silicon the ML stages use Metal; Intel Macs
  fall back to CPU automatically.

> The default pipeline runs **fully in-process** (ONNX + PyTorch) and downloads
> its models on first use — no external services required. An optional OCR
> provider (`paddleocr-vl`) needs a native `llama-server` binary; see
> [neko-server setup](#optional-paddleocr-vl).

### 1. Start the server

```bash
cd neko-server
pip install -e ".[dev]"      # registers the `neko` CLI
neko serve --reload          # http://localhost:8080
```

On first run the server downloads its models to `~/.neko/models` and preloads all
five stages — you'll see a banner listing each provider as `ready`. Sessions are
persisted under `~/.neko/sessions`.

Useful flags: `--port`, `--host`, `--verbose/-v` (HTTP + debug logs),
`--config path/to/neko-config.toml`.

### 2. Start the web client

```bash
cd neko-web
npm install
npm run dev                  # http://localhost:5173
```

The Vite dev server proxies `/api` to the server on `:8080`, so no extra config
is needed for local development. Open **http://localhost:5173** and:

1. Create a **series**, then a **chapter**.
2. **Upload** raw manga page images into the chapter.
3. Open a page in the **workspace** and run the pipeline (a single stage, or
   **run all**). Watch progress stream in live.
4. **Edit** regions, OCR, translations, and text styling on the canvas.
5. **Export** the chapter as PDF, CBZ, or a ZIP of images.

> **Pointing at a remote server?** Set the server URL and auth token in the web
> client's **Settings → Server** tab (they're stored in `localStorage`).

---

## The pipeline at a glance

| Stage | Default provider | What it does |
|---|---|---|
| **detect** | `rtdetr-comic` | Find text regions (bubble / caption / SFX); a CTD segmenter adds a text mask and a font detector adds per-region style hints. |
| **ocr** | `manga-ocr` | Read the Japanese text in each region (in-process ONNX, manga-tuned). |
| **translate** | `google-translate` | Translate to English (`deepl` also available). |
| **inpaint** | `aot` | Erase the original text from the artwork (AOT-GAN; `lama` also available). |
| **render** | `neko-renderer` | Draw the translated text back into the cleaned bubbles, fitting font size to the box. |

Providers are swappable per stage from **Settings → Models** / **Translation**, or
in `neko-server/neko-config.toml` under `[active_providers]`. Models download on
demand and are cached under `~/.neko/models`.

By default only **caption** regions flow through ocr/translate/inpaint; the
detector still finds bubbles and SFX, and you opt those into the later stages
per-region in the editor or via **Settings → Routing**.

---

## Configuration

| File | Purpose |
|---|---|
| `neko-server/neko-config.toml` | host/port, cache dirs, concurrency, active providers, region routing, CTD tiling. |
| `neko-server/.env` | secrets — `DEEPL_API_KEY`, `GOOGLE_API_KEY`, `NEKO_AUTH_TOKEN` (see `.env.example`). |
| `~/.neko/secrets.toml` | API keys set at runtime via **Settings → Translation** (chmod 0600). |
| browser `localStorage` | web client's `serverUrl`, `authToken`, and `neko:debug`. |

If `NEKO_AUTH_TOKEN` is set, every request must send `Authorization: Bearer <token>`;
leave it unset to disable auth for local use.

<a name="optional-paddleocr-vl"></a>
### Optional: the `paddleocr-vl` OCR provider

`paddleocr-vl` is a general-purpose document VLM (handles non-manga layouts,
formulas, multi-language) that runs via a native `llama.cpp` `llama-server`
subprocess. It's **not** the default and isn't needed for normal manga
translation. To enable it:

```bash
cd neko-server
python scripts/setup_llama_cpp.py   # prints the right install command for your OS/GPU
# ...install llama-server so it's on PATH, then set ocr = "paddleocr-vl" in neko-config.toml
```

---

## Development

### Server

```bash
cd neko-server
pytest                          # unit tests (slow/model-downloading tests excluded)
pytest -m slow                  # opt-in real-model integration tests
```

### Web client

```bash
cd neko-web
npm run dev        # dev server with HMR
npm run build      # type-check (tsc -b) + production bundle
npm run lint       # eslint
npx vitest         # tests (no npm "test" script; run vitest directly)
```

### Project conventions worth knowing
- **Server speaks snake_case, the web client speaks camelCase** — a converter
  bridges every request/response. Always send bodies through the API client.
- **`regions[i]` is in reading order** after detect; every downstream artifact
  (OCR, translation, edits) is aligned to that same index.
- **Stages load models lazily**: the first call to an unloaded provider returns
  `202 {loading}` and the result arrives after a `model_loaded` SSE event.
- **Sessions are crash-safe** (atomic writes) and **resume on restart** —
  `run-all` skips stages already completed on disk.

For the full design and a code-level reference, see:
- **[docs/SDD.md](docs/SDD.md)** — software design document (architecture, contracts, status).
- **[docs/codebase-reference-webui-server.md](docs/codebase-reference-webui-server.md)** — exhaustive, code-referenced reference for both web + server.

---

## Storage & data

Everything NEKO generates lives under `~/.neko/` (configurable):

```
~/.neko/
  models/            HuggingFace model cache
  sessions/<uuid>/   per-page artifacts: image, detect/ocr/translate JSON, inpaint/render PNGs, edits
  secrets.toml       runtime-set API keys
```

The web client's library catalog (series/chapters/pages + uploaded image blobs)
lives in the browser's IndexedDB (`neko-library`), keyed to the server's page
UUIDs.
