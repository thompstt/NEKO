# OCR Stage Design

**Goal:** Replace the placeholder `MangaOcrProvider` with a `PaddleOCRVLProvider` that reads Japanese text from detected bubble and caption regions using PaddleOCR-VL-1.5 (a 0.9B vision-language model) served by `llama-server` (the C binary shipped with `llama-cpp-python`). Output is `list[RecognizedText]` consumed unchanged by TRANSLATE.

**Architecture:** Subprocess `llama-server` spawned at provider `load()`, talked to over the OpenAI-compatible HTTP endpoint. The Python provider is a thin async HTTP client. Per-region sequential inference (the server is single-tenant per Llama instance). Page-level serialization is inherited from the scheduler's GPU semaphore. HTTP calls are awaitable directly — no `asyncio.to_thread` wrapper needed because `httpx.AsyncClient` already yields to the event loop while waiting.

**Why subprocess rather than in-process `llama-cpp-python`:** The original Approach A required the `PaddleOCRChatHandler` class from `llama_cpp.llama_chat_format`. During implementation we confirmed that class is not in any published `llama-cpp-python` release (verified against 0.3.23) — it exists only in third-party builds. The C `llama-server` binary, however, has had full PaddleOCR-VL multimodal support since March 2026 (handled internally by the C library, no Python convenience wrapper required). `llama-cpp-python` already ships the server binary, so the install path established in Task 1 doesn't change — only the way the provider talks to llama.cpp does.

---

## 1. Scope

**In scope:**

- New provider `PaddleOCRVLProvider` at `neko/providers/ocr/paddle_ocr_vl.py`
- GGUF main model and mmproj downloaded via `ModelManager`, registered in `ModelRegistry`
- Region filter: process `BlockType.TEXT` regions where `RegionType ∈ {BUBBLE, CAPTION}`; emit an empty-text placeholder for skipped regions so list alignment with `DetectionResult.regions` is preserved
- `llama-server` subprocess lifecycle managed inside the provider (`load()` spawns + waits for `/health`; `unload()` terminates)
- Async `httpx.AsyncClient` for chat-completion POSTs, awaited directly from `recognize()`
- `ProviderRegistry.set_active` becomes async and unloads the outgoing provider so swapping OCR options doesn't leak ~700MB of VLM into RAM
- Deletion of the current `MangaOcrProvider` and the `manga-ocr` package dependency

**Out of scope:**

- SFX recognition (deferred to manual editing)
- Manga reading-order sorting (belongs at the detection layer if added later; OCR keeps detection's region order so positional alignment with TRANSLATE / RENDER isn't broken)
- A swappable cloud OCR provider
- Per-region parallelism — single-server inference; future scale-out is `--parallel N` on `llama-server`, transparent to the provider
- API or session-format changes — the existing `POST /pipeline/pages/{id}/stages/ocr` endpoint and `ocr.json` schema are unchanged

---

## 2. Data Flow

```
DETECT artifact: DetectionResult{regions, mask, metadata}
        │
        ▼
OCR (PaddleOCRVLProvider.recognize)
  1. filter regions → BUBBLE + CAPTION → ocr_targets
  2. for each region in regions (preserves detection order):
       if region not in ocr_targets → emit empty placeholder, continue
       crop bbox with CROP_PAD_PX = 4 px, clamp to image bounds
       if crop < 8 px on either side → emit empty placeholder, continue
       async POST /v1/chat/completions to local llama-server:
         body: messages=[user[image_url(data:base64,...), "OCR:"]],
               temperature=0, max_tokens=512, logprobs=True
         normalize NFC, strip
         pseudo-confidence from mean exp(token logprob)
  3. assemble RecognizedText[] aligned 1:1 with detection.regions
        │
        ▼
OCR artifact (serialized to ocr.json)
```

The output list length always equals `len(detection.regions)`. Skipped regions (SFX, non-text blocks, degenerate crops) hold `RecognizedText(region=r, text="", confidence=0.0)`. Downstream stages can identify skipped regions by `text == ""` if they ever need to.

---

## 3. Provider Class

```python
class PaddleOCRVLProvider(OCRProvider):
    name = "paddleocr-vl"
    stage = PipelineStage.OCR
    resource_type = ResourceType.GPU

    HF_REPO_MODEL = "ggml-org/PaddleOCR-VL-1.5-GGUF"
    # Exact filenames are confirmed at implementation time by listing the
    # ggml-org/PaddleOCR-VL-1.5-GGUF repo contents — the names below match the
    # default Q4_K_M + F16 mmproj convention but should be verified.
    HF_FILE_MODEL = "PaddleOCR-VL-1.5-Q4_K_M.gguf"
    HF_FILE_MMPROJ = "mmproj-PaddleOCR-VL-1.5-F16.gguf"

    PROMPT = "OCR:"
    MAX_TOKENS = 512
    CROP_PAD_PX = 4
    MIN_CROP_PX = 8
    SERVER_HOST = "127.0.0.1"
    SERVER_STARTUP_TIMEOUT_S = 60.0
    SERVER_REQUEST_TIMEOUT_S = 60.0

    def __init__(self, model_manager: ModelManager):
        self._model_manager = model_manager
        self._proc: asyncio.subprocess.Process | None = None
        self._client: httpx.AsyncClient | None = None
        self._port: int | None = None
```

### Lifecycle

`load(progress_callback)`:

1. `ensure_model(HF_REPO_MODEL, HF_FILE_MODEL, progress=...)` — progress 0.0 → 0.45
2. `ensure_model(HF_REPO_MODEL, HF_FILE_MMPROJ, progress=...)` — progress 0.45 → 0.85
3. Pick a free port via `_pick_free_port()` (binds to `(SERVER_HOST, 0)`, reads the assigned port, releases the socket).
4. Spawn `llama-server` as a child process via `python -m llama_cpp.server` (the bundled binary, no separate install). Arguments:
   ```
   --model       <model_path>
   --clip_model_path <mmproj_path>
   --port        <picked_port>
   --host        127.0.0.1
   --n_gpu_layers -1
   --n_ctx       4096
   ```
   stdout/stderr piped to the logger at DEBUG so the C server's logs are available without flooding the default level.
5. Poll `GET http://127.0.0.1:<port>/health` every 250 ms until 200 or `SERVER_STARTUP_TIMEOUT_S` elapses. On timeout: terminate the subprocess, raise `RuntimeError`. Progress reports 0.85 → 1.0 over this window.
6. Construct `self._client = httpx.AsyncClient(base_url=f"http://{SERVER_HOST}:{port}", timeout=SERVER_REQUEST_TIMEOUT_S)` and store the port.

`unload()`:

1. If `self._client` is open, `await self._client.aclose()`; set to `None`.
2. If `self._proc` is alive, send `SIGTERM`. `await self._proc.wait()` with a 5-second timeout; on timeout, send `SIGKILL` and wait again.
3. Set `self._proc = None`, `self._port = None`.

`is_loaded` is `self._proc is not None and self._proc.returncode is None and self._client is not None`. A subprocess that crashed (non-None returncode) reports `False`, so the registry treats the provider as unhealthy and will re-load on next use.

### `recognize`

```python
async def recognize(self, image: bytes, regions: list[TextRegion]) -> list[RecognizedText]:
    pil_img = Image.open(io.BytesIO(image)).convert("RGB")
    img_w, img_h = pil_img.size

    results: list[RecognizedText] = []
    for region in regions:
        if not self._should_ocr(region):
            results.append(RecognizedText(region=region, text="", confidence=0.0))
            continue

        crop = self._crop_with_padding(pil_img, region, img_w, img_h)
        if min(crop.size) < self.MIN_CROP_PX:
            results.append(RecognizedText(region=region, text="", confidence=0.0))
            continue

        try:
            text, conf = await self._infer_one(crop, region.bounding_box)
        except Exception as exc:
            log.warning("OCR failed for region %s: %s", region.bounding_box, exc)
            text, conf = "", 0.0

        results.append(RecognizedText(region=region, text=text, confidence=conf))

    return results
```

Note: no `asyncio.to_thread` wrap. `httpx.AsyncClient.post(...)` yields to the event loop on its own while the response is in flight, so SSE / status traffic continues to flow during OCR.

### Region filter

```python
def _should_ocr(self, region: TextRegion) -> bool:
    return region.block_type == BlockType.TEXT and region.region_type in {
        RegionType.BUBBLE, RegionType.CAPTION,
    }
```

### `_infer_one`

Async; sends one HTTP request to the local llama-server.

```python
async def _infer_one(
    self,
    crop: Image.Image,
    bbox: tuple[float, float, float, float],
) -> tuple[str, float]:
    buf = io.BytesIO()
    crop.save(buf, format="PNG")
    data_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    resp = await self._client.post(
        "/v1/chat/completions",
        json={
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": data_uri}},
                    {"type": "text", "text": self.PROMPT},
                ],
            }],
            "temperature": 0.0,
            "max_tokens": self.MAX_TOKENS,
            "logprobs": True,
        },
    )
    resp.raise_for_status()
    body = resp.json()
    choice = body["choices"][0]
    raw = choice["message"]["content"] or ""
    text = unicodedata.normalize("NFC", raw).strip()
    if not text:
        return "", 0.0
    if len(text) > self.MAX_TOKENS * 4:
        log.warning("OCR runaway output (len=%d) at region %s", len(text), bbox)
        return "", 0.0
    conf = _mean_token_prob(choice.get("logprobs"))
    return text, conf
```

### `_mean_token_prob`

`exp(mean(token_logprobs))` over the response tokens. Returns `1.0` if `logprobs` is missing (some `llama-server` builds omit it from the OpenAI-compatible response). Documented in the function's docstring.

### `_pick_free_port`

```python
def _pick_free_port() -> int:
    """Ask the kernel for a free TCP port on 127.0.0.1, then release it.

    Race-tolerant: the port may be claimed by another process between this
    call and llama-server's bind. In practice this is rare on a single-host
    deployment and llama-server fails loudly if bind fails, so we don't try
    to retry. Subprocess spawn failure surfaces as a RuntimeError from load().
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((PaddleOCRVLProvider.SERVER_HOST, 0))
        return s.getsockname()[1]
```

### Why `temperature=0.0`

Greedy decoding gives deterministic output for identical input. Tests stay reproducible, and the choice matches the koharu pipeline that inspired this stage.

---

## 4. Registry Hot-Swap Refinement

`neko/runtime/registry.py`: `set_active` currently flips `_active[stage]` and returns. With a 700MB VLM, the previous provider stays resident across swaps. Change:

```python
async def set_active(self, stage: PipelineStage, name: str) -> None:
    if name not in self._providers.get(stage, {}):
        raise KeyError(f"Provider '{name}' is not registered for stage '{stage}'")
    prev_name = self._active.get(stage)
    self._active[stage] = name
    if prev_name and prev_name != name:
        prev = self._providers[stage].get(prev_name)
        if prev is not None and prev.is_loaded:
            await prev.unload()
```

`set_active` is now async. Callers:

- `neko/main.py` lifespan: iterate `config.active_providers` with `await` (small change inside the existing loop).
- `neko/api/config.py`: the route handler is already `async def`; one-line change to `await` the call.

Setting the same name twice is a no-op (no unload).

---

## 5. Model Registration

`neko/main.py` lifespan adds two entries so both files appear in the Settings model-management UI with cache-aware status. The `filename` values must match `PaddleOCRVLProvider.HF_FILE_MODEL` and `HF_FILE_MMPROJ` exactly — the same caveat about verifying filenames at implementation time applies:

```python
model_registry.add(
    repo_id="ggml-org/PaddleOCR-VL-1.5-GGUF",
    filename="PaddleOCR-VL-1.5-Q4_K_M.gguf",
    stage="ocr",
    builtin=True,
)
model_registry.add(
    repo_id="ggml-org/PaddleOCR-VL-1.5-GGUF",
    filename="mmproj-PaddleOCR-VL-1.5-F16.gguf",
    stage="ocr",
    builtin=True,
)
```

Provider registration replaces the current `MangaOcrProvider` line:

```python
from neko.providers.ocr.paddle_ocr_vl import PaddleOCRVLProvider
registry.register(PaddleOCRVLProvider(model_manager))
```

---

## 6. Concurrency Contract

| Axis | Behavior | Source |
|---|---|---|
| Per-region within a page | Sequential | The local `llama-server` subprocess serves one request at a time (no `--parallel` flag in our config); concurrent POSTs would queue inside the server anyway |
| Across pages | Queued via `Semaphore(gpu=1)` | Existing scheduler behavior; the OCR provider's `resource_type = ResourceType.GPU` plugs into this for free |
| Event loop responsiveness | Non-blocking | `httpx.AsyncClient.post(...)` yields to the event loop while the response is in flight; SSE / status / progress continue to flow without any `asyncio.to_thread` wrapper |
| Future page-level parallelism | Available without changing the `OCRProvider` ABC | Add `--parallel N` to the `llama-server` argv and raise the GPU semaphore — provider Python code is unchanged |

---

## 7. Error Handling

- **`llama-cpp-python` import error at `load()`:** raise `RuntimeError` pointing at the README install matrix (§9) and the `scripts/setup_llama_cpp.py` helper. Surfaces in the existing model-loading SSE error path.
- **`llama-server` subprocess fails to spawn:** the `asyncio.create_subprocess_exec` call raises (e.g., `FileNotFoundError` if `python -m llama_cpp.server` isn't available). Bubble up as `RuntimeError` with the original cause and a pointer to the setup utility.
- **`llama-server` startup timeout (no 200 from `/health` within `SERVER_STARTUP_TIMEOUT_S`):** terminate the subprocess, raise `RuntimeError` including the last captured stderr line if any. Long downloads happen during `ensure_model` *before* the timeout window, so a 60-second budget should be ample for server warm-up itself.
- **Subprocess dies mid-OCR:** the next HTTP call raises `httpx.ConnectError`. Caught by the per-region exception handler; that region emits an empty placeholder. `is_loaded` will return `False` (the subprocess has a non-None returncode), so the next `recognize()` call by the scheduler triggers a fresh `load()` via the registry's `get_or_load`.
- **Model file missing or corrupt:** `ModelManager.ensure_model` raises; bubble up to the scheduler, which treats provider load failures as fatal for that stage (existing behavior).
- **Per-region inference exception (HTTP error, timeout, JSON parse failure, etc.):** caught inside the loop. The region gets `RecognizedText(text="", confidence=0.0)` and a `log.warning(...)` line. One bad crop never fails the whole page.
- **Degenerate crop (< `MIN_CROP_PX` on either side after padding+clamping):** skip inference; empty placeholder.
- **Runaway or empty output:** if normalized text length exceeds `MAX_TOKENS * 4` chars or is whitespace-only, treat as empty (empty text, confidence 0.0). Log a warning that includes `region.bounding_box` for traceability.

---

## 8. Session Persistence

`neko/pipeline/session.py` requires no changes. `_serialize_stage(PipelineStage.OCR, ...)` already round-trips `list[RecognizedText]` via `model_dump()` → JSON. The new alignment guarantee (output length matches detection region count) holds across save / load / hydrate because the in-memory representation is preserved verbatim.

Sessions saved before this change remain valid. They may simply have fewer entries than their detection counterpart if the previous stub skipped non-text regions; nothing in load logic breaks.

---

## 9. Platform Support & Setup

`llama-cpp-python` is the only platform-sensitive piece of this design — the same wheel install also ships the `llama-server` binary our provider subprocesses. The provider code, ABCs, and `--n_gpu_layers -1` argument work unchanged across platforms — llama.cpp silently falls back to CPU if no GPU backend was compiled in. What differs is the **install-time build flag**, which selects the GPU backend.

### 9.1 Install Matrix

| Target | Build / Wheel | Why |
|---|---|---|
| Apple Silicon Mac (M1/M2/M3/M4) | `CMAKE_ARGS="-DGGML_METAL=on" pip install llama-cpp-python` | Native Metal kernels for Apple GPUs. |
| Intel Mac, AMD discrete GPU (e.g. Radeon Pro 5500M) | `CMAKE_ARGS="-DGGML_VULKAN=on" pip install llama-cpp-python` **plus** Vulkan SDK + MoltenVK runtime | Metal backend is known-broken on AMD discrete GPUs ([ggml-org/llama.cpp#19563](https://github.com/ggml-org/llama.cpp/issues/19563)) — produces garbage output. Vulkan via MoltenVK is the supported AMD-on-macOS path. |
| Intel Mac, AMD discrete GPU — safe default | `pip install llama-cpp-python` (CPU-only) | Correct output, no GPU acceleration. ~5–10× slower than a working GPU build. |
| Windows, NVIDIA GPU (e.g. RTX 4090) | Pre-built CUDA wheel: `pip install llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cu121/` (or `cu124`, matching installed CUDA toolkit) | Highly optimized CUDA backend; expected to be the fastest path of any target listed here for a 0.9B VLM. |
| Windows, AMD/Intel GPU | `CMAKE_ARGS="-DGGML_VULKAN=on" pip install llama-cpp-python` + Vulkan SDK | Vulkan native on Windows; no translation layer. |
| Windows, CPU-only fallback | `pip install llama-cpp-python` (PyPI pre-built wheel) | Works, slow. |
| Linux, NVIDIA GPU | Same CUDA wheel index as Windows + appropriate CUDA toolkit | Reference Linux config; not a current deployment target but documented for completeness. |

The provider config does **not** change between these. The `llama-server --n_gpu_layers -1` argument asks for full GPU offload; on CPU-only builds it's a no-op.

### 9.2 Setup Utility

A small Python helper at `neko-server/scripts/setup-llama-cpp.py` runs **before** `pip install`-ing `llama-cpp-python` and is documented in the README as the recommended first step. Its responsibilities:

1. Detect host: OS (`platform.system()`), CPU arch (`platform.machine()`), and GPU vendor (`system_profiler SPDisplaysDataType` on macOS, `wmic path win32_VideoController get name` on Windows, `lspci` on Linux).
2. Map the detection result to one of the rows in §9.1.
3. Print the recommended install command and a one-paragraph rationale (including any caveats — e.g. "AMD on Intel Mac: Metal disabled due to ggml-org/llama.cpp#19563, recommending Vulkan/MoltenVK or CPU-only").
4. Offer `--apply` to run the install in a subprocess after a `[y/N]` confirmation; otherwise just prints. Default is print-only so the user can review.
5. Exit 0 on a recognized configuration; exit 2 with a short message if the detection result doesn't map to any row (so the user can install manually from the README matrix).

The script is **separate** from the provider code, has no runtime dependency on the rest of `neko-server`, and is safe to run in a fresh checkout before any other install steps. It does not download model files — those are deferred to the provider's `load()` and managed by `ModelManager` exactly as for detection.

### 9.3 Targeted Configurations for This Project

The two known deployment environments for this codebase:

- **Now: Intel Mac with AMD discrete GPU.** Default recommendation is CPU-only — correctness over throughput, no external SDK. If the user wants AMD GPU acceleration, the setup utility points at the Vulkan/MoltenVK path (MoltenVK SDK download, env var setup). The Metal path is explicitly disabled in the utility's mapping for this configuration.
- **Future: Windows with NVIDIA RTX 4090.** Setup utility recommends the pre-built CUDA wheel. No `cmake` build required — pip pulls a CUDA-linked binary. This will be substantially faster than any macOS path: expect a few hundred milliseconds per region versus several seconds CPU-only on the Mac.

### 9.4 Runtime Self-Check

The provider's `load()` adds one defensive line after spawning the subprocess: if `llama_cpp.llama_supports_gpu_offload()` is False, log an `INFO` line noting CPU-only operation. (The Python wrapper exposes this function as a thin query over the bundled C library, so it answers correctly regardless of how the binary is actually invoked.) This makes it obvious from the server log whether OCR is running on GPU or CPU on first model load, which is a frequent debugging question.

---

## 10. Dependencies

`neko-server/pyproject.toml`:

- **Add:** `llama-cpp-python` (no upper bound; ships the `llama-server` binary the provider subprocesses). Install command is **platform-specific** — see §9.1. The README references the install matrix and the setup utility as the recommended install path; `pip install -e ".[dev]"` alone is not sufficient on hosts that need a GPU backend.
- **Add (or promote from dev):** `httpx` (the provider's HTTP client). It was previously listed only under `[project.optional-dependencies] dev` for tests; promote to runtime since `recognize()` depends on it.
- **Remove:** `manga-ocr`. Do **not** remove `torch` — `neko/providers/inpainting/lama.py` imports it directly. (The original plan called for dropping torch as an orphan of manga-ocr; that turned out to be wrong, and Task 1 correctly kept it.)

---

## 11. Testing

### Unit — `tests/test_providers/test_paddle_ocr_vl.py` (no real model, no real server)

Tests inject a stand-in for `httpx.AsyncClient` directly into `self._client`. `ModelManager.ensure_model` is mocked to return a path. Subprocess spawn is patched away so tests don't shell out: `_load()`-touching tests monkeypatch `asyncio.create_subprocess_exec` with a coroutine that returns a fake `Process` whose `returncode` is `None` and `terminate()` / `wait()` are no-ops, and patch the health-poll to return 200 immediately.

A `FakeAsyncClient` exposes `.post(url, json)` returning a canned response object with `.json()` returning `{"choices": [{"message": {"content": "..."}, "logprobs": {...}}]}` and `.raise_for_status()` as a no-op.

Cases:

- Happy path: three BUBBLE regions → three populated `RecognizedText`, list length matches.
- Mixed: BUBBLE + CAPTION + SFX → SFX entry is empty-text, confidence 0, no HTTP call for it.
- Non-text block (`BlockType.PICTURE`): empty placeholder, no HTTP call.
- Degenerate crop (< 8 px after padding): empty placeholder, no HTTP call.
- Per-region exception (`httpx.ConnectError` or `httpx.HTTPStatusError`): failed region is empty placeholder; other regions complete; warning logged.
- Missing `logprobs` in response: confidence falls back to 1.0.
- Output normalization: input `"ｱｲｳ\n"` → `"アイウ"` (NFC + strip).
- Crop padding clamps to image bounds (region at corner doesn't crop outside the image).
- Output list length always equals input region length.
- Both GGUF and mmproj are requested via `ensure_model` during `load()`.
- `load()` spawns a subprocess with the correct argv (model path, mmproj, port, `--n_gpu_layers -1`) and waits for `/health` before declaring ready.
- `unload()` calls `terminate()` and awaits `wait()`; sets `_proc` and `_client` to None; `is_loaded` returns False after.
- A subprocess with non-None `returncode` reports `is_loaded == False` (so the registry can re-load).

### Registry — `tests/test_runtime/test_registry.py`

- `await registry.set_active(stage, B)` after previously-active `A` was loaded → `A.unload()` was awaited and `A.is_loaded` is False.
- Setting the same name twice does *not* call `unload`.
- Setting a name that isn't registered raises `KeyError` (existing behavior preserved).

### Scheduler — `tests/test_pipeline/test_scheduler.py`

- Existing OCR dispatch test continues to pass (no signature change to `provider.recognize`).
- Add (or strengthen) an assertion that OCR holds the GPU semaphore for the duration of its run.

### Integration — opt-in, marked `@pytest.mark.slow` and `@pytest.mark.requires_model`

A single end-to-end run: download real GGUF + mmproj on first run via `ModelManager`, OCR a small fixture page `tests/fixtures/ocr_smoke.png` containing one known bubble with text known in advance, assert the output matches an expected substring regex. Default `pytest` excludes these; opt-in via `pytest -m slow`.

---

## 12. Files Changed

| File | Change |
|---|---|
| `neko-server/scripts/setup-llama-cpp.py` | NEW — host detection + recommended install command, optional `--apply` |
| `neko-server/neko/providers/ocr/paddle_ocr_vl.py` | NEW — `PaddleOCRVLProvider` |
| `neko-server/neko/providers/ocr/manga_ocr.py` | DELETE |
| `neko-server/neko/runtime/registry.py` | `set_active` becomes async, unloads outgoing provider |
| `neko-server/neko/main.py` | Swap `MangaOcrProvider` → `PaddleOCRVLProvider`; register two OCR model files in `ModelRegistry`; `await registry.set_active(...)` in the lifespan loop |
| `neko-server/neko/api/config.py` | `await` updated `set_active` call |
| `neko-server/pyproject.toml` | Add `llama-cpp-python`; drop `manga-ocr` and orphan deps |
| `neko-server/README.md` | Add install matrix (§9.1) and setup-utility usage |
| `neko-server/tests/test_providers/test_paddle_ocr_vl.py` | NEW |
| `neko-server/tests/test_providers/test_manga_ocr.py` | DELETE if it exists |
| `neko-server/tests/test_runtime/test_registry.py` | Add unload-on-swap cases |
| `neko-server/tests/test_pipeline/test_scheduler.py` | Strengthen GPU-semaphore assertion if not already present |
| `neko-server/tests/fixtures/ocr_smoke.png` | NEW — single-bubble smoke fixture for the opt-in integration test |
