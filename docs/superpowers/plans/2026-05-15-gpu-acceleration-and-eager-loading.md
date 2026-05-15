# GPU Acceleration & Eager Provider Loading — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cut per-page wall time on the 2019 Intel MBP from ~55 s to ~26–30 s by enabling CoreML GPU inference for CTD-segmenter, eliminate first-page lazy-load latency by eagerly preloading every stage at server startup with per-stage fallback chains, and quiet CoreML's chatty native warnings.

**Architecture:** Three sequential workstreams in this order:
1. **Workstream A (CTD CoreML):** Per-model opt-in to CoreML EP via `device.py:onnx_providers(want_coreml=True)`, `coreml_options(model_label)`, and a new `provider_options` parameter on `CTDSegmenter`. CoreML compiled `.mlmodelc` cached under `~/.neko/models/coreml-cache/ctd/`.
2. **Workstream C (Log noise):** `ort.set_default_logger_severity(3)` plus per-session `SessionOptions.log_severity_level=3` for CoreML sessions. Inference errors still surface (they're at ERROR severity).
3. **Workstream B (Eager preload + fallback):** New `FALLBACK_ORDER` table + `iter_role_chain` + `preload_with_fallback` on `ProviderRegistry`. `main.py` lifespan replaces the existing `preload_stages` loop with a sequential walk of every (stage, role). API providers without credentials silently skipped. `Stability` skipped because `inpaint()` is `NotImplementedError`. `config.preload_stages` removed.

A→C→B keeps the lazy-load safety net in place until the eager flow is fully validated.

**Tech Stack:** Python 3.10+, FastAPI lifespan, `onnxruntime>=1.17` (currently 1.23.2 with bundled CoreML EP on macOS), PyTorch with MPS, pytest + pytest-asyncio, existing `EventBus` SSE plumbing, frontend already consumes `model_load_error` (`WorkspaceView.tsx:115`, `EventStream.swift:132`).

**Reference spec:** `docs/superpowers/specs/2026-05-15-gpu-acceleration-and-eager-loading-design.md`

---

## File Map

### Server (`neko-server/`)

| File | Workstream | Change |
|---|---|---|
| `neko/runtime/device.py` | A, C | Add `want_coreml` param to `onnx_providers()`, add `coreml_options(model_label)` helper, add `quiet_ort_logging()` helper. Drop the old Intel-Mac CoreML disable comment block. |
| `neko/providers/detection/ctd_segmenter.py` | A, C | Accept `provider_options` in `__init__`. Pass `SessionOptions(log_severity_level=3)` and `provider_options` to `ort.InferenceSession`. |
| `neko/runtime/registry.py` | B | Add `FALLBACK_ORDER` constant, `iter_role_chain()` method, `preload_with_fallback()` method, `_provider_eligible()` helper. |
| `neko/runtime/config.py` | B | Remove `preload_stages` field; ignore the key in legacy TOML by dropping the parse block. |
| `neko/main.py` | A, B, C | Call `quiet_ort_logging()` once. Pass CoreML providers + options to CTD only. Replace the `for stage in config.preload_stages` loop with sequential `preload_with_fallback()` calls. |

### Tests (`neko-server/tests/`)

| File | Workstream | Change |
|---|---|---|
| `tests/test_runtime/test_device.py` (new) | A, C | Cover `onnx_providers(want_coreml=True/False)`, `coreml_options()`, `quiet_ort_logging()`. |
| `tests/test_providers/test_ctd_segmenter.py` | A, C | Add a test that `provider_options` and the severity-set `SessionOptions` are forwarded to `ort.InferenceSession`. |
| `tests/test_runtime/test_registry.py` | B | Tests for `iter_role_chain`, `preload_with_fallback` (success path, fallback path, all-fail path, ineligible-provider skip). |
| `tests/test_runtime/test_config.py` | B | Add a test that legacy TOML containing `preload_stages` parses cleanly without the field on the config object. |

### Frontend / iOS

No changes required.

---

## Task ordering rationale

| Order | Task | Workstream | Why now |
|---|---|---|---|
| 1 | `device.py` per-model CoreML helpers + tests | A | Foundation; nothing else depends on its old shape. |
| 2 | `device.py` log quieting helper + test | C | Same file as #1; ride the same edit. |
| 3 | `ctd_segmenter.py` accepts `provider_options` + test | A, C | Consumer of the new helpers. |
| 4 | `main.py` wires CoreML for CTD only + calls `quiet_ort_logging()` | A, C | Validates A+C end-to-end before B starts. **Manual smoke test step here.** |
| 5 | `registry.py` `FALLBACK_ORDER` + `iter_role_chain` + tests | B | Pure data + iterator; no I/O. |
| 6 | `registry.py` `preload_with_fallback` + `_provider_eligible` + tests | B | Builds on #5. |
| 7 | `config.py` drop `preload_stages` + test | B | Independent; lands before main.py wiring. |
| 8 | `main.py` swaps preload loop for `preload_with_fallback` calls | B | Final wiring. **Manual smoke test step here.** |

---

## Task 1 — `device.py`: per-model CoreML helpers

**Workstream:** A

**Files:**
- Modify: `neko-server/neko/runtime/device.py`
- Create: `neko-server/tests/test_runtime/test_device.py`

### Step 1.1 — Read the current file

- [ ] Read `neko-server/neko/runtime/device.py` in full so the edits in step 1.3 use the correct surrounding context. Current contents (44 lines): two functions `torch_device()` and `onnx_providers()`. The latter has a hard-coded Intel-Mac CoreML disable.

### Step 1.2 — Write failing tests

- [ ] **Create `neko-server/tests/test_runtime/test_device.py`:**

```python
"""Tests for neko.runtime.device helpers."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from neko.runtime import device as device_mod


class TestOnnxProvidersDefault:
    def test_default_is_cpu_only_when_no_coreml(self):
        with patch.object(device_mod, "_available_ort_providers",
                          return_value={"CPUExecutionProvider"}):
            assert device_mod.onnx_providers() == ["CPUExecutionProvider"]

    def test_default_omits_coreml_even_when_available(self):
        with patch.object(device_mod, "_available_ort_providers",
                          return_value={"CoreMLExecutionProvider", "CPUExecutionProvider"}):
            assert device_mod.onnx_providers() == ["CPUExecutionProvider"]


class TestOnnxProvidersWantCoreml:
    def test_includes_coreml_when_available(self):
        with patch.object(device_mod, "_available_ort_providers",
                          return_value={"CoreMLExecutionProvider", "CPUExecutionProvider"}):
            assert device_mod.onnx_providers(want_coreml=True) == [
                "CoreMLExecutionProvider", "CPUExecutionProvider",
            ]

    def test_falls_back_to_cpu_when_coreml_unavailable(self):
        with patch.object(device_mod, "_available_ort_providers",
                          return_value={"CPUExecutionProvider"}):
            assert device_mod.onnx_providers(want_coreml=True) == ["CPUExecutionProvider"]


class TestCoremlOptions:
    def test_returns_two_dicts_aligned_with_providers(self, tmp_path):
        with patch.object(device_mod, "_coreml_cache_root", return_value=tmp_path):
            opts = device_mod.coreml_options("ctd")
        assert len(opts) == 2
        assert opts[0]["MLComputeUnits"] == "CPUAndGPU"
        assert opts[0]["ModelCacheDirectory"] == str(tmp_path / "ctd")
        assert opts[1] == {}

    def test_creates_cache_subdir(self, tmp_path):
        with patch.object(device_mod, "_coreml_cache_root", return_value=tmp_path):
            device_mod.coreml_options("ctd")
        assert (tmp_path / "ctd").is_dir()
```

- [ ] **Run the tests to confirm they fail** (functions don't exist yet):

```bash
cd neko-server && pytest tests/test_runtime/test_device.py -v
```

Expected: All tests fail with `AttributeError: module 'neko.runtime.device' has no attribute '_available_ort_providers'` (and similar for `coreml_options`).

### Step 1.3 — Implement the helpers

- [ ] **Replace the body of `neko-server/neko/runtime/device.py` with:**

```python
"""Hardware auto-detection for inference backends."""
from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)


_COREML_CACHE_ROOT = Path("~/.neko/models/coreml-cache").expanduser()


def _coreml_cache_root() -> Path:
    """Return the root directory under which per-model CoreML caches live.

    Indirection so tests can monkeypatch the root.
    """
    return _COREML_CACHE_ROOT


def _available_ort_providers() -> set[str]:
    """Return the set of execution providers ORT discovered in this build.

    Indirection so tests can monkeypatch without importing onnxruntime.
    """
    import onnxruntime as ort
    return set(ort.get_available_providers())


def torch_device() -> "torch.device":
    """Return the best available torch device (CUDA > MPS > CPU)."""
    import torch

    if torch.cuda.is_available():
        name = torch.cuda.get_device_name(0)
        log.info("Using CUDA device: %s", name)
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        log.info("Using MPS device (Metal, CPU fallback enabled)")
        return torch.device("mps")
    log.info("No GPU available, using CPU for PyTorch")
    return torch.device("cpu")


def onnx_providers(want_coreml: bool = False) -> list[str]:
    """Return ONNX Runtime execution providers in priority order.

    `want_coreml=True` opts a single model into CoreML EP. We default to
    off because most ONNX models in this app either fail under CoreML
    (rtdetr-comic) or run slower than CPU (manga-ocr ViT encoder/decoder).
    Only CTD-segmenter actually benefits.
    """
    available = _available_ort_providers()
    providers: list[str] = []
    if want_coreml and "CoreMLExecutionProvider" in available:
        providers.append("CoreMLExecutionProvider")
        log.info("ONNX Runtime: CoreMLExecutionProvider enabled (per-model opt-in)")
    elif want_coreml:
        log.info("ONNX Runtime: CoreMLExecutionProvider requested but unavailable; falling back to CPU")
    if "CUDAExecutionProvider" in available:
        providers.append("CUDAExecutionProvider")
        log.info("ONNX Runtime: CUDAExecutionProvider available")
    providers.append("CPUExecutionProvider")
    return providers


def coreml_options(model_label: str) -> list[dict]:
    """Provider options for a CoreML+CPU provider list.

    Pins MLComputeUnits to CPUAndGPU because the 2019 Intel MBP has no
    Apple Neural Engine and CoreML's ANE-only path silently degrades to
    CPU there. Persists the compiled .mlmodelc under
    `<cache_root>/<model_label>/` so server restarts skip the ~2.5 s
    CoreML compile.

    The returned list is positional: index 0 aligns with
    CoreMLExecutionProvider, index 1 with CPUExecutionProvider.
    """
    cache_dir = _coreml_cache_root() / model_label
    cache_dir.mkdir(parents=True, exist_ok=True)
    return [
        {"MLComputeUnits": "CPUAndGPU", "ModelCacheDirectory": str(cache_dir)},
        {},
    ]
```

(Keep the file ASCII; no NSLog suppression here. Quiet logging lives in step 2.)

### Step 1.4 — Run the tests

- [ ] Run: `cd neko-server && pytest tests/test_runtime/test_device.py -v`

Expected: all 6 tests pass.

### Step 1.5 — Commit

- [ ] Commit:

```bash
cd neko-server && git add neko/runtime/device.py tests/test_runtime/test_device.py
git commit -m "feat(device): per-model CoreML opt-in with cache dir helper"
```

---

## Task 2 — `device.py`: ORT log quieting

**Workstream:** C

**Files:**
- Modify: `neko-server/neko/runtime/device.py`
- Modify: `neko-server/tests/test_runtime/test_device.py`

### Step 2.1 — Write failing test

- [ ] **Append to `neko-server/tests/test_runtime/test_device.py`:**

```python
class TestQuietOrtLogging:
    def test_sets_default_severity_to_error(self):
        calls = []
        def fake_set(level): calls.append(level)
        with patch.object(device_mod, "_set_ort_default_severity", side_effect=fake_set):
            device_mod.quiet_ort_logging()
        assert calls == [3]

    def test_severity_argument_passes_through(self):
        calls = []
        def fake_set(level): calls.append(level)
        with patch.object(device_mod, "_set_ort_default_severity", side_effect=fake_set):
            device_mod.quiet_ort_logging(severity=2)
        assert calls == [2]
```

- [ ] **Run the tests** to confirm they fail:

```bash
cd neko-server && pytest tests/test_runtime/test_device.py::TestQuietOrtLogging -v
```

Expected: `AttributeError: ... '_set_ort_default_severity'`.

### Step 2.2 — Implement

- [ ] **Append to `neko-server/neko/runtime/device.py`:**

```python
def _set_ort_default_severity(level: int) -> None:
    """Indirection over ort.set_default_logger_severity for testability."""
    import onnxruntime as ort
    ort.set_default_logger_severity(level)


def quiet_ort_logging(severity: int = 3) -> None:
    """Lower ORT's default logger severity to silence CoreML EP noise.

    ORT severity scale: 0=VERBOSE, 1=INFO, 2=WARNING, 3=ERROR, 4=FATAL.
    Default 3 keeps actionable messages (kernel execution failures) and
    suppresses the IsInputSupported / GetCapability warnings that the
    CoreML EP emits during graph-partition planning.

    Apple's native NSLog "Context leak detected, CoreAnalytics returned
    false" line is NOT silenced here — suppressing it requires os.dup2
    on file descriptor 2, which is invasive enough to defer.
    """
    _set_ort_default_severity(severity)
    log.info("ORT default logger severity set to %d", severity)
```

### Step 2.3 — Run the tests

- [ ] Run: `cd neko-server && pytest tests/test_runtime/test_device.py -v`

Expected: all 8 tests in the file pass.

### Step 2.4 — Commit

- [ ] Commit:

```bash
cd neko-server && git add neko/runtime/device.py tests/test_runtime/test_device.py
git commit -m "feat(device): quiet_ort_logging() to suppress CoreML EP warning spam"
```

---

## Task 3 — `CTDSegmenter`: accept `provider_options`

**Workstream:** A, C

**Files:**
- Modify: `neko-server/neko/providers/detection/ctd_segmenter.py:31-43`
- Modify: `neko-server/tests/test_providers/test_ctd_segmenter.py`

### Step 3.1 — Write failing test

- [ ] **Append to `neko-server/tests/test_providers/test_ctd_segmenter.py`:**

```python
class TestCTDSegmenterLoadWithProviderOptions:
    """Verify provider_options + a quieted SessionOptions are forwarded
    to ort.InferenceSession when the provider loads."""

    @pytest.mark.asyncio
    async def test_load_forwards_provider_options(self, monkeypatch, tmp_path):
        from neko.providers.detection.ctd_segmenter import CTDSegmenter

        captured = {}

        class _DownloadsStub:
            async def ensure(self, repo, filename):
                p = tmp_path / "model.onnx"
                p.write_bytes(b"x")
                return p

        class _FakeSession:
            def __init__(self, model_path, sess_options=None, providers=None,
                         provider_options=None):
                captured["model_path"] = model_path
                captured["sess_options"] = sess_options
                captured["providers"] = providers
                captured["provider_options"] = provider_options
            def get_inputs(self):
                class _IO:
                    name = "images"
                return [_IO()]

        # Patch onnxruntime BEFORE the provider's load() imports it.
        import onnxruntime as ort
        monkeypatch.setattr(ort, "InferenceSession", _FakeSession)

        seg = CTDSegmenter(
            downloads=_DownloadsStub(),
            onnx_providers=["CoreMLExecutionProvider", "CPUExecutionProvider"],
            provider_options=[{"MLComputeUnits": "CPUAndGPU"}, {}],
        )
        await seg.load()

        assert captured["providers"] == ["CoreMLExecutionProvider", "CPUExecutionProvider"]
        assert captured["provider_options"] == [{"MLComputeUnits": "CPUAndGPU"}, {}]
        # Severity set to 3 (ERROR) on the SessionOptions.
        assert captured["sess_options"].log_severity_level == 3

    @pytest.mark.asyncio
    async def test_load_without_provider_options_still_works(self, monkeypatch, tmp_path):
        from neko.providers.detection.ctd_segmenter import CTDSegmenter

        captured = {}

        class _DownloadsStub:
            async def ensure(self, repo, filename):
                p = tmp_path / "model.onnx"
                p.write_bytes(b"x")
                return p

        class _FakeSession:
            def __init__(self, model_path, sess_options=None, providers=None,
                         provider_options=None):
                captured["provider_options"] = provider_options
                captured["providers"] = providers
            def get_inputs(self):
                class _IO:
                    name = "images"
                return [_IO()]

        import onnxruntime as ort
        monkeypatch.setattr(ort, "InferenceSession", _FakeSession)

        seg = CTDSegmenter(downloads=_DownloadsStub())
        await seg.load()

        assert captured["providers"] == ["CPUExecutionProvider"]
        assert captured["provider_options"] is None
```

- [ ] **Run the tests** to confirm they fail (signature doesn't accept `provider_options` yet):

```bash
cd neko-server && pytest tests/test_providers/test_ctd_segmenter.py::TestCTDSegmenterLoadWithProviderOptions -v
```

Expected: `TypeError: __init__() got an unexpected keyword argument 'provider_options'`.

### Step 3.2 — Implement

- [ ] **Replace `neko-server/neko/providers/detection/ctd_segmenter.py:31-43` with:**

```python
    def __init__(
        self,
        downloads: DownloadManager | None,
        onnx_providers: list[str] | None = None,
        provider_options: list[dict] | None = None,
    ):
        self._downloads = downloads
        self._session = None
        self._onnx_providers = onnx_providers
        self._provider_options = provider_options

    async def load(self, progress_callback=None) -> None:
        import onnxruntime as ort

        model_path = await self._downloads.ensure(self.HF_REPO, self.HF_FILE)
        providers = self._onnx_providers or ["CPUExecutionProvider"]
        sess_options = ort.SessionOptions()
        # CoreML EP emits chatty native warnings during graph partitioning;
        # quiet them at the session level. Inference errors stay visible
        # because they're at ERROR severity.
        sess_options.log_severity_level = 3
        self._session = ort.InferenceSession(
            str(model_path),
            sess_options=sess_options,
            providers=providers,
            provider_options=self._provider_options,
        )
```

### Step 3.3 — Run the tests

- [ ] Run the new test plus the existing CTD tests to make sure nothing regresses:

```bash
cd neko-server && pytest tests/test_providers/test_ctd_segmenter.py -v
```

Expected: all tests pass (the existing `_FakeORTSession` tests are unaffected because they assign `seg._session` directly without calling `load()`).

### Step 3.4 — Commit

- [ ] Commit:

```bash
cd neko-server && git add neko/providers/detection/ctd_segmenter.py tests/test_providers/test_ctd_segmenter.py
git commit -m "feat(ctd): accept provider_options + quiet session-level ORT logs"
```

---

## Task 4 — `main.py`: wire CoreML for CTD + call `quiet_ort_logging()`

**Workstream:** A, C

**Files:**
- Modify: `neko-server/neko/main.py:30, 184-191`

### Step 4.1 — Read the current wiring

- [ ] Re-read `neko-server/neko/main.py:184-200`. Current shape:

```python
device = torch_device()
ort_providers = onnx_providers()

registry.register(RTDETRDetector(downloads=download_manager, onnx_providers=ort_providers))
registry.register(CTDSegmenter(downloads=download_manager, onnx_providers=ort_providers))
registry.register(FontDetector(downloads=download_manager, onnx_providers=ort_providers))
...
```

The local variable name `ort_providers` shadows the imported function. We'll rename the variable to `ort_providers_cpu` for clarity.

### Step 4.2 — Edit imports

- [ ] **Edit `neko-server/neko/main.py:30`** — change:

```python
from neko.runtime.device import torch_device, onnx_providers
```

to:

```python
from neko.runtime.device import torch_device, onnx_providers, coreml_options, quiet_ort_logging
```

### Step 4.3 — Edit hardware-detect block and CTD registration

- [ ] **Replace `neko-server/neko/main.py:184-191`** (the `# Auto-detect hardware` block through the FontDetector registration) with:

```python
        # Auto-detect hardware
        device = torch_device()
        quiet_ort_logging()
        ort_providers_cpu = onnx_providers()
        ort_providers_ctd = onnx_providers(want_coreml=True)
        ctd_provider_options = coreml_options("ctd")

        # Register all providers (not loaded, just registered)
        registry.register(RTDETRDetector(downloads=download_manager, onnx_providers=ort_providers_cpu))
        registry.register(CTDSegmenter(
            downloads=download_manager,
            onnx_providers=ort_providers_ctd,
            provider_options=ctd_provider_options,
        ))
        registry.register(FontDetector(downloads=download_manager, onnx_providers=ort_providers_cpu))
```

(The remaining provider registrations below FontDetector are unchanged. The existing call sites that took `onnx_providers=ort_providers` continue to work via the renamed `ort_providers_cpu`.)

### Step 4.4 — Verify the rest of `main.py` still references the renamed variable correctly

- [ ] Run a quick grep to confirm no stale `ort_providers` reference remains in `main.py`:

```bash
cd neko-server && grep -n "ort_providers" neko/main.py
```

Expected output: only the new `ort_providers_cpu`, `ort_providers_ctd`, and the four registration lines that consume them. No bare `ort_providers` variable use.

- [ ] Update lines that still say `onnx_providers=ort_providers` (MangaOcr is the other consumer in that block — it should stay on CPU). The PaddleOCR-VL line passes nothing; leave it alone. Final consumer list expected:
  - `RTDETRDetector(... onnx_providers=ort_providers_cpu)`
  - `CTDSegmenter(... onnx_providers=ort_providers_ctd, provider_options=ctd_provider_options)`
  - `FontDetector(... onnx_providers=ort_providers_cpu)`
  - `MangaOcrProvider(... onnx_providers=ort_providers_cpu)` ← change this if it currently says `ort_providers`

If MangaOcr still says `ort_providers`, fix it to `ort_providers_cpu`.

### Step 4.5 — Run the full test suite

- [ ] Run:

```bash
cd neko-server && pytest -v
```

Expected: all tests pass (no regressions; integration tests don't need a real model — they stub providers).

### Step 4.6 — Manual smoke test (REQUIRED before continuing to Task 5)

- [ ] Start the server fresh:

```bash
cd neko-server && uvicorn neko.main:create_app --factory --reload --port 8080
```

- [ ] Through the web UI (`http://localhost:8080`) or via API, upload a manga page and run the detect stage. Confirm:
  - Server logs show CoreML registration noise has shrunk dramatically (most `IsInputSupported` warnings gone).
  - The `~/.neko/models/coreml-cache/ctd/` directory appears and contains compiled artifacts after first run.
  - `~/.neko/perf-YYYYMMDD.jsonl` shows the `ctd-segmenter` `inference_ms` dropped from ~30,000 to ~4,000–6,000 ms.
  - The detect stage returns the same number of regions / mask shape as before.

- [ ] Stop the server, restart it, run another page. Confirm CTD load time on the second start is ≤500 ms (cache hit) instead of ~2,500 ms.

- [ ] Note any unexpected behavior here before proceeding.

### Step 4.7 — Commit

- [ ] Commit:

```bash
cd neko-server && git add neko/main.py
git commit -m "feat(main): wire CoreML EP for CTD-segmenter only, call quiet_ort_logging()"
```

---

## Task 5 — `registry.py`: `FALLBACK_ORDER` + `iter_role_chain`

**Workstream:** B

**Files:**
- Modify: `neko-server/neko/runtime/registry.py`
- Modify: `neko-server/tests/test_runtime/test_registry.py`

### Step 5.1 — Write failing tests

- [ ] **Append to `neko-server/tests/test_runtime/test_registry.py`:**

```python
# ---------------------------------------------------------------------------
# iter_role_chain
# ---------------------------------------------------------------------------

from neko.providers.base import (
    DetectorProvider, OCRProvider, TranslatorProvider, InpainterProvider,
    SegmenterProvider, FontDetectorProvider, RendererProvider,
)


def _make_named_provider(base_cls, name, stage, role="primary",
                          resource_type=None):
    from neko.core.enums import ResourceType
    rt = resource_type or ResourceType.CPU

    class _P(base_cls):
        def __init__(self):
            self._loaded = False
        async def load(self, progress_callback=None): self._loaded = True
        async def unload(self): self._loaded = False
        @property
        def is_loaded(self): return self._loaded
        async def detect(self, image): return None
        async def recognize(self, image, regions): return []
        async def translate(self, texts): return []
        async def inpaint(self, image, regions, mask_data=None): return image
        async def segment(self, image): return None
        async def detect_fonts(self, image, regions): return []
        async def render(self, image, translations): return image

    p = _P()
    p.name = name
    p.stage = stage
    p.role = role
    p.resource_type = rt
    return p


class TestIterRoleChain:
    def test_active_first_then_other_primaries_in_fallback_order(self, registry):
        rtdetr = _make_named_provider(DetectorProvider, "rtdetr-comic", PipelineStage.DETECT)
        gv = _make_named_provider(DetectorProvider, "google-vision", PipelineStage.DETECT)
        registry.register(rtdetr)
        registry.register(gv)
        registry._active[PipelineStage.DETECT] = "google-vision"

        chain = list(registry.iter_role_chain(PipelineStage.DETECT, "primary"))
        names = [p.name for p in chain]
        assert names == ["google-vision", "rtdetr-comic"]

    def test_inpaint_default_order_is_aot_lama_stability(self, registry):
        aot = _make_named_provider(InpainterProvider, "aot", PipelineStage.INPAINT)
        lama = _make_named_provider(InpainterProvider, "lama", PipelineStage.INPAINT)
        stab = _make_named_provider(InpainterProvider, "stability", PipelineStage.INPAINT)
        registry.register(aot); registry.register(lama); registry.register(stab)
        # No active set → chain follows the FALLBACK_ORDER list directly.
        chain = list(registry.iter_role_chain(PipelineStage.INPAINT, "primary"))
        assert [p.name for p in chain] == ["aot", "lama", "stability"]

    def test_skips_providers_with_wrong_role(self, registry):
        primary = _make_named_provider(DetectorProvider, "rtdetr-comic", PipelineStage.DETECT)
        seg = _make_named_provider(SegmenterProvider, "ctd-segmenter",
                                    PipelineStage.DETECT, role="segmenter")
        registry.register(primary); registry.register(seg)
        chain = list(registry.iter_role_chain(PipelineStage.DETECT, "primary"))
        assert [p.name for p in chain] == ["rtdetr-comic"]

    def test_role_with_no_fallback_yields_active_only(self, registry):
        seg = _make_named_provider(SegmenterProvider, "ctd-segmenter",
                                    PipelineStage.DETECT, role="segmenter")
        registry.register(seg)
        chain = list(registry.iter_role_chain(PipelineStage.DETECT, "segmenter"))
        assert [p.name for p in chain] == ["ctd-segmenter"]

    def test_unknown_active_provider_still_yields_fallback_siblings(self, registry):
        rtdetr = _make_named_provider(DetectorProvider, "rtdetr-comic", PipelineStage.DETECT)
        gv = _make_named_provider(DetectorProvider, "google-vision", PipelineStage.DETECT)
        registry.register(rtdetr); registry.register(gv)
        registry._active[PipelineStage.DETECT] = "nonexistent"
        chain = list(registry.iter_role_chain(PipelineStage.DETECT, "primary"))
        # Active is unknown → skipped; remaining items in FALLBACK_ORDER yielded in order.
        assert [p.name for p in chain] == ["rtdetr-comic", "google-vision"]
```

- [ ] **Run the tests** to confirm they fail:

```bash
cd neko-server && pytest tests/test_runtime/test_registry.py::TestIterRoleChain -v
```

Expected: `AttributeError: 'ProviderRegistry' object has no attribute 'iter_role_chain'`.

### Step 5.2 — Implement

- [ ] **Edit `neko-server/neko/runtime/registry.py`** — add at module level after the imports (just below the existing `ProgressCallback = ...` line):

```python
# Per (stage, role) ordered fallback lists. The active provider for the
# (stage, role) pair is tried first; everything else in this list is tried
# in order. Roles with a single occupant (segmenter, font_detector, render)
# are intentionally absent — there is nothing to fall back to.
FALLBACK_ORDER: dict[tuple[PipelineStage, str], list[str]] = {
    (PipelineStage.DETECT, "primary"): ["rtdetr-comic", "google-vision"],
    (PipelineStage.OCR, "primary"): ["paddleocr-vl", "manga-ocr"],
    (PipelineStage.TRANSLATE, "primary"): ["deepl", "google-translate"],
    (PipelineStage.INPAINT, "primary"): ["aot", "lama", "stability"],
}
```

- [ ] **Add `iter_role_chain` as a method on `ProviderRegistry`** (place it just before the existing `# Introspection` comment block):

```python
    def iter_role_chain(self, stage: PipelineStage, role: str):
        """Yield candidate providers for (stage, role) in fallback order.

        Order is: the currently-active provider (if it matches *role*),
        then every provider listed in FALLBACK_ORDER for this (stage, role)
        that is registered and has the matching role, skipping the active
        one to avoid double-yielding. Roles with a single occupant yield
        just the active provider (if registered).

        Yields BaseProvider instances. Caller is responsible for
        eligibility filtering (e.g. API providers without credentials).
        """
        providers_for_stage = self._providers.get(stage, {})
        active_name = self._active.get(stage)

        seen: set[str] = set()
        if active_name and active_name in providers_for_stage:
            active = providers_for_stage[active_name]
            if getattr(active, "role", "primary") == role:
                seen.add(active_name)
                yield active

        for name in FALLBACK_ORDER.get((stage, role), []):
            if name in seen:
                continue
            provider = providers_for_stage.get(name)
            if provider is None:
                continue
            if getattr(provider, "role", "primary") != role:
                continue
            seen.add(name)
            yield provider
```

### Step 5.3 — Run the tests

- [ ] Run:

```bash
cd neko-server && pytest tests/test_runtime/test_registry.py -v
```

Expected: all tests pass (existing registry tests + the 5 new ones).

### Step 5.4 — Commit

- [ ] Commit:

```bash
cd neko-server && git add neko/runtime/registry.py tests/test_runtime/test_registry.py
git commit -m "feat(registry): FALLBACK_ORDER table + iter_role_chain"
```

---

## Task 6 — `registry.py`: `preload_with_fallback` + eligibility

**Workstream:** B

**Files:**
- Modify: `neko-server/neko/runtime/registry.py`
- Modify: `neko-server/tests/test_runtime/test_registry.py`

### Step 6.1 — Write failing tests

- [ ] **Append to `neko-server/tests/test_runtime/test_registry.py`:**

```python
# ---------------------------------------------------------------------------
# preload_with_fallback
# ---------------------------------------------------------------------------

class _CapturingBus:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []
    async def publish(self, event_type, payload):
        self.events.append((event_type, payload))


@pytest.fixture
def capturing_bus():
    return _CapturingBus()


@pytest.fixture
def registry_with_bus(capturing_bus):
    return ProviderRegistry(capturing_bus)


class _FailingDetector(DetectorProvider):
    name = "rtdetr-comic"
    stage = PipelineStage.DETECT
    resource_type = None  # set in __init__
    role = "primary"
    def __init__(self):
        from neko.core.enums import ResourceType
        self.resource_type = ResourceType.GPU
        self._loaded = False
    async def load(self, progress_callback=None):
        raise RuntimeError("model file missing")
    async def unload(self): self._loaded = False
    @property
    def is_loaded(self): return self._loaded
    async def detect(self, image): return None


class TestPreloadWithFallbackSuccessPath:
    @pytest.mark.asyncio
    async def test_active_loads_successfully_returns_active(self, registry_with_bus, capturing_bus):
        rtdetr = _make_named_provider(DetectorProvider, "rtdetr-comic", PipelineStage.DETECT)
        registry_with_bus.register(rtdetr)
        registry_with_bus._active[PipelineStage.DETECT] = "rtdetr-comic"

        result = await registry_with_bus.preload_with_fallback(PipelineStage.DETECT, "primary")
        assert result is rtdetr
        assert rtdetr.is_loaded
        # Exactly one model_loaded event, no model_load_error events.
        types = [e[0] for e in capturing_bus.events]
        assert "model_loaded" in types
        assert "model_load_error" not in types


class TestPreloadWithFallbackFallsBack:
    @pytest.mark.asyncio
    async def test_active_fails_fallback_loads_active_swapped(
        self, registry_with_bus, capturing_bus
    ):
        rtdetr = _FailingDetector()
        gv = _make_named_provider(DetectorProvider, "google-vision", PipelineStage.DETECT)
        registry_with_bus.register(rtdetr)
        registry_with_bus.register(gv)
        registry_with_bus._active[PipelineStage.DETECT] = "rtdetr-comic"

        result = await registry_with_bus.preload_with_fallback(PipelineStage.DETECT, "primary")
        assert result is gv
        # _active swapped to the one that loaded.
        assert registry_with_bus.get_active_name(PipelineStage.DETECT) == "google-vision"
        # One error for rtdetr, one success for google-vision.
        types = [e[0] for e in capturing_bus.events]
        assert "model_load_error" in types
        assert "model_loaded" in types


class TestPreloadWithFallbackAllFail:
    @pytest.mark.asyncio
    async def test_all_fail_returns_none_emits_error_per_attempt(
        self, registry_with_bus, capturing_bus
    ):
        rtdetr = _FailingDetector()

        class _AlsoFailing(DetectorProvider):
            name = "google-vision"
            stage = PipelineStage.DETECT
            role = "primary"
            def __init__(self):
                from neko.core.enums import ResourceType
                self.resource_type = ResourceType.NETWORK
                self._loaded = False
            async def load(self, progress_callback=None):
                raise RuntimeError("missing api key")
            async def unload(self): pass
            @property
            def is_loaded(self): return self._loaded
            async def detect(self, image): return None

        registry_with_bus.register(rtdetr)
        registry_with_bus.register(_AlsoFailing())
        registry_with_bus._active[PipelineStage.DETECT] = "rtdetr-comic"

        result = await registry_with_bus.preload_with_fallback(PipelineStage.DETECT, "primary")
        assert result is None
        # Two model_load_error events, no model_loaded.
        types = [e[0] for e in capturing_bus.events]
        assert types.count("model_load_error") == 2
        assert "model_loaded" not in types


class TestPreloadWithFallbackEligibility:
    @pytest.mark.asyncio
    async def test_stability_inpainter_is_skipped_silently(
        self, registry_with_bus, capturing_bus
    ):
        from neko.providers.inpainting.stability import StabilityInpainter
        aot = _make_named_provider(InpainterProvider, "aot", PipelineStage.INPAINT)
        stab = StabilityInpainter()
        registry_with_bus.register(aot)
        registry_with_bus.register(stab)
        registry_with_bus._active[PipelineStage.INPAINT] = "aot"

        result = await registry_with_bus.preload_with_fallback(PipelineStage.INPAINT, "primary")
        assert result is aot
        # Stability is never attempted → no error event for it.
        for evt_type, payload in capturing_bus.events:
            assert payload.get("provider") != "stability"

    @pytest.mark.asyncio
    async def test_deepl_without_api_key_is_skipped(
        self, registry_with_bus, capturing_bus
    ):
        from neko.providers.translation.deepl import DeepLTranslator
        from neko.providers.translation.google_translate import GoogleTranslator
        deepl = DeepLTranslator(api_key=None)
        gt = GoogleTranslator(api_key="fake-key")
        registry_with_bus.register(deepl)
        registry_with_bus.register(gt)
        registry_with_bus._active[PipelineStage.TRANSLATE] = "deepl"

        result = await registry_with_bus.preload_with_fallback(PipelineStage.TRANSLATE, "primary")
        assert result is gt
        # No model_load_error for DeepL — it was skipped, not attempted.
        for evt_type, payload in capturing_bus.events:
            if evt_type == "model_load_error":
                assert payload["provider"] != "deepl"
```

- [ ] **Run** to confirm failure:

```bash
cd neko-server && pytest tests/test_runtime/test_registry.py::TestPreloadWithFallbackSuccessPath tests/test_runtime/test_registry.py::TestPreloadWithFallbackFallsBack tests/test_runtime/test_registry.py::TestPreloadWithFallbackAllFail tests/test_runtime/test_registry.py::TestPreloadWithFallbackEligibility -v
```

Expected: all four classes' tests fail with `AttributeError: 'ProviderRegistry' object has no attribute 'preload_with_fallback'`.

### Step 6.2 — Implement eligibility helper + preload method

- [ ] **Add to `neko-server/neko/runtime/registry.py`** (near the top, after `FALLBACK_ORDER`):

```python
def _provider_eligible(provider) -> tuple[bool, str | None]:
    """Return (eligible, skip_reason) for a fallback candidate.

    Eligibility is intentionally narrow:
    - Stability inpainter is a stub (`inpaint()` raises NotImplementedError).
    - DeepL / Google Translate / Google Vision require an api_key.

    Anything else is eligible. Returning (False, reason) means
    `preload_with_fallback` skips this provider silently — no
    model_load_error is emitted, since "no credentials" is a config
    issue, not a load failure worth toasting.
    """
    name = getattr(provider, "name", "")
    if name == "stability":
        return False, "stability inpainter has no implementation yet"
    if name == "deepl" and not getattr(provider, "_api_key", None):
        return False, "DEEPL_API_KEY not configured"
    if name == "google-translate" and not getattr(provider, "_api_key", None):
        return False, "GOOGLE_API_KEY not configured"
    if name == "google-vision" and not getattr(provider, "_api_key", None):
        return False, "GOOGLE_VISION_API_KEY not configured"
    return True, None
```

- [ ] **Add `preload_with_fallback` as a method on `ProviderRegistry`** (place it just before `start_background_load`):

```python
    async def preload_with_fallback(
        self, stage: PipelineStage, role: str,
    ) -> "BaseProvider | None":
        """Walk the (stage, role) chain and load the first eligible provider.

        On success, sets _active[stage] to the provider that loaded and
        emits ``model_loaded``. On per-candidate failure emits
        ``model_load_error``. Ineligible candidates (e.g. API providers
        without credentials) are skipped silently. Returns the loaded
        provider or None if every candidate failed or was ineligible.
        """
        for provider in self.iter_role_chain(stage, role):
            eligible, reason = _provider_eligible(provider)
            if not eligible:
                log.info(
                    "preload: skipping provider '%s' for (%s, %s): %s",
                    provider.name, stage.value, role, reason,
                )
                continue

            log.info(
                "preload: attempting provider '%s' for (%s, %s)...",
                provider.name, stage.value, role,
            )
            try:
                await provider.load()
            except Exception as exc:
                log.warning(
                    "preload: provider '%s' for (%s, %s) failed: %s",
                    provider.name, stage.value, role, exc,
                )
                await self._event_bus.publish("model_load_error", {
                    "stage": stage.value,
                    "provider": provider.name,
                    "error": f"{type(exc).__name__}: {exc}",
                })
                continue

            # Success: swap _active only for primary role (auxiliaries
            # aren't tracked in _active and have no siblings).
            if role == "primary":
                self._active[stage] = provider.name
            await self._event_bus.publish("model_loaded", {
                "stage": stage.value,
                "provider": provider.name,
            })
            log.info(
                "preload: provider '%s' loaded for (%s, %s)",
                provider.name, stage.value, role,
            )
            return provider

        log.error(
            "preload: no provider could be loaded for (%s, %s)",
            stage.value, role,
        )
        return None
```

### Step 6.3 — Run the tests

- [ ] Run:

```bash
cd neko-server && pytest tests/test_runtime/test_registry.py -v
```

Expected: all tests pass.

### Step 6.4 — Commit

- [ ] Commit:

```bash
cd neko-server && git add neko/runtime/registry.py tests/test_runtime/test_registry.py
git commit -m "feat(registry): preload_with_fallback with per-candidate eligibility"
```

---

## Task 7 — `config.py`: drop `preload_stages`

**Workstream:** B

**Files:**
- Modify: `neko-server/neko/runtime/config.py:59, 124-133, 161`
- Modify: `neko-server/tests/test_runtime/test_config.py`

### Step 7.1 — Write failing test

- [ ] **Append to `neko-server/tests/test_runtime/test_config.py`:**

```python
class TestPreloadStagesIsIgnored:
    """Legacy TOML files may carry a `preload_stages` key from the old
    behavior. The field is removed from ServerConfig; reading the file
    must not error and must not surface the key on the config object.
    """

    def test_legacy_preload_stages_in_toml_is_ignored(self, tmp_path):
        from neko.runtime.config import ServerConfig

        toml_path = tmp_path / "config.toml"
        toml_path.write_text(
            'preload_stages = ["detect", "ocr"]\n'
            'host = "127.0.0.1"\n'
        )

        config = ServerConfig(config_path=toml_path)
        assert config.host == "127.0.0.1"
        assert not hasattr(config, "preload_stages")

    def test_no_preload_stages_in_toml_save_output(self, tmp_path):
        from neko.runtime.config import ServerConfig
        toml_path = tmp_path / "config.toml"
        toml_path.write_text('host = "127.0.0.1"\n')
        config = ServerConfig(config_path=toml_path)
        config.save()

        import tomli
        saved = tomli.loads(toml_path.read_text())
        assert "preload_stages" not in saved
```

- [ ] **Run** to confirm failure:

```bash
cd neko-server && pytest tests/test_runtime/test_config.py::TestPreloadStagesIsIgnored -v
```

Expected: at least the second test fails (`preload_stages` is currently in `save()` output). The first test may already pass if Pydantic's `extra="ignore"` is forgiving — but it must remain true after removal.

### Step 7.2 — Remove the field

- [ ] **Delete line 59** of `neko-server/neko/runtime/config.py`:

```python
    preload_stages: list[PipelineStage] = []
```

- [ ] **Delete lines 124-133** of `neko-server/neko/runtime/config.py` (the `# Preload stages` block):

```python
        # Preload stages
        preload_raw = toml_data.get("preload_stages", [])
        if preload_raw and "preload_stages" not in data:
            stages = []
            for s in preload_raw:
                try:
                    stages.append(PipelineStage(s))
                except ValueError:
                    pass
            data["preload_stages"] = stages
```

- [ ] **Delete line 161** (inside the `data` dict in `save()`):

```python
            "preload_stages": [s.value for s in self.preload_stages],
```

### Step 7.3 — Run the tests

- [ ] Run:

```bash
cd neko-server && pytest tests/test_runtime/test_config.py -v
```

Expected: all config tests pass.

### Step 7.4 — Commit

- [ ] Commit:

```bash
cd neko-server && git add neko/runtime/config.py tests/test_runtime/test_config.py
git commit -m "chore(config): drop preload_stages field; legacy TOML key ignored"
```

---

## Task 8 — `main.py`: replace preload loop with `preload_with_fallback` calls

**Workstream:** B

**Files:**
- Modify: `neko-server/neko/main.py:212-224`

### Step 8.1 — Read current preload block

- [ ] Re-read `neko-server/neko/main.py:212-224`. Current shape:

```python
        # Preload configured stages.  Detection providers are not
        # interchangeable (detector, segmenter, font-detector each serve a
        # distinct role) so never fall back across provider types.
        for stage in config.preload_stages:
            active_name = registry.get_active_name(stage)
            try:
                log.info("Preloading provider for stage '%s'...", stage.value)
                await registry.get_or_load(stage)
            except Exception as exc:
                log.warning(
                    "Failed to preload '%s' for stage '%s': %s",
                    active_name, stage.value, exc,
                )
```

### Step 8.2 — Replace with explicit per-(stage, role) calls

- [ ] **Replace `neko-server/neko/main.py:212-224`** with:

```python
        # Eagerly preload every stage so the first page run pays no
        # model-load latency. Per-stage role chains live in registry.py
        # FALLBACK_ORDER; preload_with_fallback walks them, swaps _active
        # to whichever provider loads, and emits model_loaded /
        # model_load_error events for the frontend to toast. Failures are
        # non-fatal — the user can re-download or fix credentials and the
        # rest of the pipeline stays usable.
        await registry.preload_with_fallback(PipelineStage.DETECT, "primary")
        await registry.preload_with_fallback(PipelineStage.DETECT, "segmenter")
        await registry.preload_with_fallback(PipelineStage.DETECT, "font_detector")
        await registry.preload_with_fallback(PipelineStage.OCR, "primary")
        await registry.preload_with_fallback(PipelineStage.TRANSLATE, "primary")
        await registry.preload_with_fallback(PipelineStage.INPAINT, "primary")
        await registry.preload_with_fallback(PipelineStage.RENDER, "primary")
```

- [ ] If `PipelineStage` isn't already imported in `main.py`, add it. Check:

```bash
cd neko-server && grep -n "from neko.core.enums" neko/main.py
```

If `PipelineStage` is missing, add `from neko.core.enums import PipelineStage` near the other `neko` imports.

### Step 8.3 — Run the test suite

- [ ] Run:

```bash
cd neko-server && pytest -v
```

Expected: all tests pass. Integration tests stub providers and don't depend on real load timing.

### Step 8.4 — Manual smoke test (REQUIRED before completion)

- [ ] Stop any running server. Start fresh:

```bash
cd neko-server && uvicorn neko.main:create_app --factory --port 8080
```

(Note: omit `--reload` for the smoke test so we can observe the cold-start sequence cleanly.)

- [ ] In the server logs, confirm you see one of these two patterns per stage during startup:

```
INFO ... preload: attempting provider 'rtdetr-comic' for (detect, primary)...
INFO ... preload: provider 'rtdetr-comic' loaded for (detect, primary)
```

or, when a provider is missing/credentials absent:

```
INFO ... preload: skipping provider 'deepl' for (translate, primary): DEEPL_API_KEY not configured
INFO ... preload: attempting provider 'google-translate' for (translate, primary)...
INFO ... preload: provider 'google-translate' loaded for (translate, primary)
```

- [ ] Confirm the server reaches "Application startup complete" without crashing even if some models or credentials are missing.

- [ ] Open the web UI. Verify:
  - On a stage whose model failed to load, you see a toast (`model_load_error` is consumed by `WorkspaceView.tsx:115`).
  - Upload a manga page and run the full pipeline. Confirm there's no "model loading" delay before the first stage.
  - Per-page wall time matches the spec's expectations (~26–30 s on the 2019 MBP).

- [ ] Note any unexpected behavior here. Don't proceed to the commit if anything looks off.

### Step 8.5 — Commit

- [ ] Commit:

```bash
cd neko-server && git add neko/main.py
git commit -m "feat(main): eager preload all stages with per-role fallback chains"
```

---

## Task 9 — Final verification & CLAUDE.md sweep

**Files:**
- Modify (if stale): `CLAUDE.md`

### Step 9.1 — Run the full server test suite

- [ ] From repo root:

```bash
cd neko-server && pytest -v
```

Expected: all tests pass. No skipped tests beyond the existing `slow`-marked integration set.

### Step 9.2 — Update CLAUDE.md if needed

- [ ] Skim `/Users/thompson/Desktop/game/CLAUDE.md` for any sentence that contradicts the new behavior. Likely-affected areas:
  - "Provider loading is lazy with dedup — first caller loads, others await" — this is now half-true. Eager preload happens at startup; lazy load remains the safety net for hot-swap. Update to: "Providers are eagerly preloaded at startup with per-stage fallback chains; lazy load remains as a safety net for hot-swap config changes."
- [ ] If you make a change, commit:

```bash
cd /Users/thompson/Desktop/game && git add CLAUDE.md
git commit -m "docs(claude): note eager preload + per-stage fallback"
```

### Step 9.3 — Confirm cold-start UX

- [ ] On the 2019 Intel MBP target hardware:

```bash
rm -rf ~/.neko/models/coreml-cache/  # force a CoreML compile this run
cd neko-server && time uvicorn neko.main:create_app --factory --port 8080
```

Wait for "Application startup complete." then Ctrl-C. Note the elapsed time — expected ~12–15 s for the cold start (LaMa MPS warmup + CTD CoreML compile + others).

- [ ] Restart without removing the cache:

```bash
cd neko-server && time uvicorn neko.main:create_app --factory --port 8080
```

Note the elapsed time — expected meaningfully shorter (CTD load drops from ~2.5 s to ~300 ms because the `.mlmodelc` is cached).

- [ ] Done.

---

## Self-review

**Spec coverage:**
- Workstream A (CTD CoreML): Tasks 1, 3, 4 ✅
- Workstream B (Eager preload + fallback): Tasks 5, 6, 7, 8 ✅
- Workstream C (Log noise): Tasks 2, 3 (session-level), 4 (global call) ✅
- File map matches spec section "File map" ✅
- Hard-coded inpaint order `aot → lama → stability` reflected in Task 5 (`FALLBACK_ORDER`) ✅
- Detection auxiliary failures non-fatal (server keeps starting): Task 6 always returns from `preload_with_fallback`, Task 8 awaits it without try/except — non-fatal by construction ✅
- `config.preload_stages` dropped, legacy TOML ignored: Task 7 ✅
- CoreML model cache persistence (`ModelCacheDirectory`): Task 1 (`coreml_options`), exercised in Task 4 smoke test ✅

**Placeholder scan:** None spotted — every step has executable code or commands.

**Type consistency:**
- `iter_role_chain` is the same name across spec, Task 5 implementation, and Task 6 callers ✅
- `preload_with_fallback(stage, role)` signature consistent across Tasks 6 and 8 ✅
- `coreml_options(model_label)` return shape (`list[dict]`) consistent between Task 1 and Task 3 test ✅
- `quiet_ort_logging(severity=3)` signature consistent between Task 2 and Task 4 ✅
- Provider names match the actual `name = ...` class attributes verified against the codebase ✅
