# Pipeline Completion — Inpainting, Translation, Rendering

**Status:** Design
**Date:** 2026-05-13
**Stages addressed:** INPAINT, TRANSLATE, RENDER

## Goals

Finish the three remaining pipeline stages so a manga page can be uploaded, processed end-to-end, and exported as a translated image.

- **INPAINT:** add `mayocream/aot-inpainting` as the new default inpainter. Keep `mayocream/lama-manga` registered as a switchable alternative.
- **TRANSLATE:** ship working DeepL and Google Cloud Translation v3 providers. Translation is API-only for v1 (no local LLM).
- **RENDER:** implement a horizontal-LTR English text renderer based on the koharu algorithm, using Pillow.

## Non-goals

- Local LLM translation (e.g., gemma, qwen-translator). Defer.
- Vertical CJK output layout. v1 renders horizontal LTR English only.
- Contour-based bubble fitting (rendering text against the polygon shape of the bubble). v1 uses bounding-box fitting.
- Per-line editing of translations from the canvas / re-render of a single region. Handled by separate UI work.
- Real-API CI tests against DeepL/Google. Verified manually pre-merge.

## Existing state (digest)

Everything below is already in place — this design extends, it does not refactor.

- **Contracts (`core/`)** — `TextRegion`, `RecognizedText`, `TranslatedText`, `FontHints` (with `text_color`, `stroke_color`, `stroke_width`, `font_size`, `line_spacing`, `direction`, `angle`), and the provider ABCs are stable. No changes.
- **Scheduler** — already dispatches INPAINT(image, regions, mask), TRANSLATE(texts), RENDER(cleaned_image, translations) and chains them via the dependency DAG.
- **Sessions** — persist all stage artifacts; INPAINT/RENDER stored as raw PNG bytes already.
- **Frontend** — `NEKOClient.runInpaint/runTranslation/runRender` and `WorkspaceViewModel` already call the endpoints and fetch artifacts. No Swift changes needed for this work; UI just stops getting 501s.
- **Download manager** — handles HuggingFace downloads with bundles (extra_files), resume, SHA256, progress events. Adding AOT is a single `model_registry.add(...)` line.
- **Inpainting today** — `LaMaProvider` (`mayocream/lama-manga`) is fully implemented with bubble-mask-aware dilation, white-pixel expansion, flat-fill fast path, and crop-window inference for >4096px pages.
- **Translation today** — `DeepLTranslator.translate()` raises `NotImplementedError`.
- **Rendering today** — `NekoRenderer.render()` raises `NotImplementedError`.

## File layout

```
neko-server/neko/
  providers/
    inpainting/
      aot.py                     NEW: AOTProvider, becomes default
      lama.py                    KEPT untouched, registered as alt
    translation/
      deepl.py                   MODIFIED: real implementation
      google_translate.py        NEW: Google v3 service-account
    rendering/
      neko_renderer.py           MODIFIED: real implementation
      _layout.py                 NEW: bubble-fit + word-wrap algorithm
  assets/
    fonts/
      Bangers-Regular.ttf        NEW: OFL-1.1, vendored
  runtime/
    config.py                    MODIFIED: 3 new fields, default INPAINT flips
  main.py                        MODIFIED: register new providers & model
pyproject.toml                   MODIFIED: + google-cloud-translate
```

## Inpainting

### AOTProvider (`providers/inpainting/aot.py`)

```python
class AOTProvider(InpainterProvider):
    name = "aot"
    stage = PipelineStage.INPAINT
    resource_type = ResourceType.GPU

    HF_REPO = "mayocream/aot-inpainting"
    HF_FILE = "model.safetensors"
    MAX_SIDE = 1024
    PAD_MOD = 8
```

#### Architecture

AOTGenerator (per the model card):

- 4-channel input: `[mask, R, G, B]`
- 3-channel RGB output
- Base channels: 32
- 10 AOT blocks
- Dilation rates: `[2, 4, 8, 16]`
- Gated convolutions + repeated context-mixing blocks

Architecture lives in the same module as the provider (matches the `lama.py` pattern). At implementation time, the channel order will be verified against the repo's `config.json`; if it's RGB+mask instead of mask+RGB, the `cat` order in the forward call flips.

#### `load(progress_callback)`

1. `path = await self._downloads.ensure(HF_REPO, HF_FILE)`
2. Build `AOTGenerator()`, `load_file(path)` (safetensors), `load_state_dict(..., strict=False)`.
3. `.to(self._device).eval()`.

#### `inpaint(image_bytes, regions, mask_data) -> bytes`

Per koharu's flow — no preprocessing beyond what AOT was trained for. The text mask is built from region bounding boxes only.

1. Decode PNG → `np.ndarray` shape `(H, W, 3)`.
2. Build a binary mask: zeros, then `mask[y0:y1, x0:x1] = 255` for each region's bounding box. (`mask_data` is ignored for AOT — that's LaMa-specific bubble-id machinery.)
3. If mask is all-zeros → return original bytes unchanged.
4. `scale = min(1.0, MAX_SIDE / max(H, W))`. If `scale < 1`, downscale image (INTER_AREA) and mask (INTER_NEAREST) to `(H', W')`.
5. Pad image and mask on the right/bottom to the next multiple of 8 → `(Hp, Wp)`.
6. To device tensors:
   - `img_t = image / 255.0` shape `(1, 3, Hp, Wp)`
   - `mask_t = (mask > 127).float()` shape `(1, 1, Hp, Wp)`
   - `masked = img_t * (1 - mask_t)`
   - `net_in = cat([mask_t, masked], dim=1)` — 4 channels, mask first
7. `with torch.no_grad(): pred = model(net_in)` → `(1, 3, Hp, Wp)`.
8. Unpad to `(3, H', W')`; bilinear-upscale to `(3, H, W)`.
9. Upscale the resized mask back to `(H, W)` (nearest).
10. `composite = original * (1 - mask) + pred * mask`.
11. Encode PNG → bytes.

#### Resource

GPU semaphore. Falls back to CPU when no CUDA/MPS, just slower.

### LaMa stays untouched

`lama.py` is not modified. It remains registered under name `"lama"` and is selectable from the Settings provider-picker for users who want to compare quality or who specifically want the Fourier-based behavior on uniform-color bubbles where the flat-fill fast path is a win.

## Translation

Both providers implement `TranslatorProvider.translate(texts) -> list[TranslatedText]`. Source language fixed to JA; target fixed to EN-US for v1. Stage fails the whole batch on any unrecoverable error (no partial results).

### DeepL (`providers/translation/deepl.py`)

```python
class DeepLTranslator(TranslatorProvider):
    name = "deepl"
    stage = PipelineStage.TRANSLATE
    resource_type = ResourceType.NETWORK

    SOURCE_LANG = "JA"
    TARGET_LANG = "EN-US"
    BATCH_SIZE = 50
```

- **Init** takes `api_key: str | None` from `ServerConfig.deepl_api_key`. Stored as-is; validated in `load()`.
- **Endpoint routing**: keys ending in `:fx` → `https://api-free.deepl.com/v2/translate`. Otherwise → `https://api.deepl.com/v2/translate`. Header `Authorization: DeepL-Auth-Key {key}`.
- **HTTP client**: shared `httpx.AsyncClient` (httpx is already a project dep). We hit the REST API directly rather than pull in the DeepL Python SDK — surface area is two endpoints and async fits the rest of the codebase.
- **`load()`**: raises `RuntimeError("DEEPL_API_KEY not set")` if `api_key is None or empty`. Otherwise no-op (no model to warm); flips `_loaded = True`.
- **`translate(texts)`**:
  1. Filter out indices whose `.text.strip()` is empty — they'll be returned as `TranslatedText(translated_text="")`.
  2. Chunk non-empty inputs into groups of ≤50.
  3. Per chunk, POST `{"text":[...], "source_lang":"JA", "target_lang":"EN-US"}`.
  4. Map response `translations[i].text` back to input indices preserving original order.
  5. One retry on 429/5xx with 1s backoff. After that, any non-2xx → `RuntimeError`.

### Google (`providers/translation/google_translate.py`)

```python
class GoogleTranslator(TranslatorProvider):
    name = "google-translate"
    stage = PipelineStage.TRANSLATE
    resource_type = ResourceType.NETWORK

    SOURCE_LANG = "ja"
    TARGET_LANG = "en-US"
    BATCH_SIZE = 128
```

- **Init** takes `credentials_path: str | None` and `project_id: str | None` from `ServerConfig.google_application_credentials` + `ServerConfig.google_project_id`.
- **`load()`**:
  1. Resolves credentials path; missing → `RuntimeError("GOOGLE_APPLICATION_CREDENTIALS not set")`.
  2. If `project_id` not configured, reads the `project_id` field from the credentials JSON.
  3. Constructs `google.cloud.translate_v3.TranslationServiceAsyncClient` with `service_account.Credentials.from_service_account_file(path)`.
  4. Caches client + parent string `f"projects/{project_id}/locations/global"`.
- **`translate(texts)`**:
  1. Same empty-filter and order-preservation behavior as DeepL.
  2. Chunk into ≤128.
  3. Per chunk, `await client.translate_text(parent=..., contents=[...], source_language_code="ja", target_language_code="en-US", mime_type="text/plain")`.
  4. Map `response.translations[i].translated_text` back by index. Fail the stage on any unrecovered exception.

### Config additions for translation

```python
# runtime/config.py — new ServerConfig fields
google_application_credentials: str | None = None
google_project_id: str | None = None
```

`pydantic-settings` already maps these from the env vars of the same name (uppercase). `GOOGLE_APPLICATION_CREDENTIALS` is the canonical Google env var, so users with existing setups just work.

### Dependency

Add `google-cloud-translate>=3.15.0` to `[project.dependencies]` in `pyproject.toml`. DeepL needs no new dep.

## Rendering

Pillow-based renderer that composites translated text over the inpainted image.

### Files

- `providers/rendering/neko_renderer.py` — provider, image I/O, region iteration.
- `providers/rendering/_layout.py` — pure fit-and-wrap algorithm. No PIL dep in the math; testable in isolation.
- `neko/assets/fonts/Bangers-Regular.ttf` — vendored. SIL Open Font License (OFL-1.1), ~80 KB, from Google Fonts. Accessed via `importlib.resources.files("neko") / "assets" / "fonts" / "Bangers-Regular.ttf"`.

### Provider class

```python
class NekoRenderer(RendererProvider):
    name = "neko-renderer"
    stage = PipelineStage.RENDER
    resource_type = ResourceType.CPU

    PADDING_RATIO = 0.05
    MIN_FONT_SIZE = 8
    DEFAULT_STROKE_WIDTH = 2
```

- **Init** takes `font_path: str | None`. If None, resolves bundled Bangers via `importlib.resources`.
- **`load()`** verifies the font file exists and is readable by `ImageFont.truetype`.

### `render(image_bytes, translations) -> bytes`

1. `image = PIL.Image.open(BytesIO(image_bytes)).convert("RGB")` — this is the cleaned inpaint.
2. `draw = ImageDraw.Draw(image)`.
3. For each `t` in `translations`:
   - `text = t.translated_text.strip()`; skip if empty.
   - `region = t.original.region`; `hints = region.font_hints` (may be `None`).
   - `layout = fit_text_to_box(text, region.bounding_box, hints, font_path)`.
   - Draw each laid-out line.
4. Encode result as PNG → bytes.

### Layout algorithm (`_layout.fit_text_to_box`)

```
box_w, box_h = bbox width, height
pad          = max(2, min(box_w, box_h) * PADDING_RATIO)
inner_w      = box_w - 2*pad
inner_h      = box_h - 2*pad

# Start size from hint, else heuristic; clamp to inner_h
start_size = clamp(
    hints.font_size if hints else box_h * 0.35,
    MIN_FONT_SIZE,
    int(inner_h),
)

# Binary-search the largest font size whose wrapped lines fit inner_w x inner_h
lo, hi, best = MIN_FONT_SIZE, start_size, MIN_FONT_SIZE
while lo <= hi:
    size  = (lo + hi) // 2
    font  = ImageFont.truetype(font_path, size)
    lines = word_wrap(text, font, inner_w)
    line_h  = (ascent + descent) * (hints.line_spacing if hints else 1.1)
    total_h = len(lines) * line_h
    max_w   = max(text_width(line, font) for line in lines)
    if max_w <= inner_w and total_h <= inner_h:
        best = size
        lo = size + 1
    else:
        hi = size - 1

# Render at `best`. If best == MIN_FONT_SIZE and still doesn't fit,
# render anyway — overflow is preferable to dropping the line.
```

**`word_wrap(text, font, max_w)`** — greedy word fit:

- Split on whitespace; punctuation stays glued to its word.
- Append word to current line if `text_width(line + " " + word) <= max_w`, else flush.
- A single word wider than `max_w` gets its own line (overflows). No mid-word character break in v1.

This is the Latin analog of koharu's ICU4X line-break — whitespace is enough for EN-US.

### Drawing

After binary search picks `best`:

```python
font  = ImageFont.truetype(font_path, best)
lines = word_wrap(text, font, inner_w)
ascent, descent = font.getmetrics()
line_h  = (ascent + descent) * (hints.line_spacing if hints else 1.1)
total_h = len(lines) * line_h

cx, cy = bbox center
y = cy - total_h / 2 + ascent
for line in lines:
    line_w = text_width(line, font)
    x = cx - line_w / 2
    draw.text(
        (x, y),
        line,
        font=font,
        fill=tuple(hints.text_color)         if hints else (0, 0, 0),
        stroke_width=(int(hints.stroke_width) if hints and hints.stroke_width else DEFAULT_STROKE_WIDTH),
        stroke_fill=tuple(hints.stroke_color) if hints else (255, 255, 255),
    )
    y += line_h
```

Stroke is always drawn (default 2px white). Text color defaults to black, stroke to white.

### Coordinate system

`TextRegion.bounding_box = (x0, y0, x1, y1)` in original-image pixel coords. The cleaned inpaint is the same dimensions as the original (AOT composites back; LaMa already returns original size). Bbox applies directly — no rescaling.

## Config & main.py wiring

### `runtime/config.py`

```python
# New ServerConfig fields
google_application_credentials: str | None = None
google_project_id: str | None = None
font_path: str | None = None

# Default-provider flip
_DEFAULT_PROVIDERS[PipelineStage.INPAINT] = "aot"   # was "lama"
```

`ServerConfig.save()` adds the three new fields to its TOML output.

### `main.py` lifespan

After existing imports:

```python
from neko.providers.inpainting.aot import AOTProvider
from neko.providers.translation.google_translate import GoogleTranslator
```

Alongside existing `model_registry.add(...)` calls:

```python
model_registry.add(
    repo_id=AOTProvider.HF_REPO,
    filename=AOTProvider.HF_FILE,
    stage="inpaint",
    builtin=True,
)
```

Alongside existing `registry.register(...)` calls:

```python
registry.register(AOTProvider(downloads=download_manager))
# LaMaProvider already registered — unchanged
registry.register(GoogleTranslator(
    credentials_path=config.google_application_credentials,
    project_id=config.google_project_id,
))
# DeepLTranslator construction switches from () to (api_key=config.deepl_api_key)
# NekoRenderer construction switches from () to (font_path=config.font_path)
```

### Package data

`Bangers-Regular.ttf` ships in the wheel. Verify the project's `[tool.setuptools.package-data]` (or equivalent) globs `neko/assets/fonts/*.ttf`; add if missing.

### Migration

- Existing users with `lama` in their TOML keep using LaMa. `_DEFAULT_PROVIDERS` only seeds keys absent from the TOML; the change only affects fresh installs.
- Existing users add `GOOGLE_APPLICATION_CREDENTIALS` and `GOOGLE_PROJECT_ID` to `.env` if they want Google translation. Until then, Google fails fast in `load()` and DeepL keeps working.

## Testing

### Inpainting — `tests/providers/inpainting/test_aot.py`

- `test_aot_provider_metadata` — name/stage/resource_type/HF constants.
- `test_aot_load_downloads_model` — fake `DownloadManager` returns a stub safetensors path; `is_loaded` flips.
- `test_aot_inpaint_empty_regions_returns_original` — `regions=[]` → returned bytes decode to the original.
- `test_aot_inpaint_mask_only_touches_masked_pixels` — 64×64 image, single 20×20 region, mocked model returns a constant color. Assert inside-bbox pixels match the mock, outside pixels unchanged. Verifies composite.
- `test_aot_pad_to_mod_8` — feed a 100×100 image; output is 100×100, no leaked padding rows/cols.
- `test_aot_downscale_when_max_side_exceeded` — 2048×1024 in; output back to 2048×1024 and the tensor seen by `model(...)` had `max(shape) <= 1024 + PAD_MOD-1`.

LaMa tests are unchanged.

### Translation — `tests/providers/translation/`

`test_deepl.py`:

- `test_load_without_key_raises` — `RuntimeError`.
- `test_endpoint_routing` — `:fx` key → free URL; plain key → pro URL. Asserted via `httpx.AsyncClient.post` mock.
- `test_translate_batches_at_50` — 75 inputs → 2 POSTs.
- `test_translate_preserves_order_and_empty_strings` — mixed input; empties pass through as `translated_text=""`, non-empties get mocked translations, order preserved.
- `test_translate_propagates_errors` — 5xx after retry → `RuntimeError`.

`test_google_translate.py`:

- `test_load_without_credentials_raises`.
- `test_load_reads_project_id_from_json` — credentials JSON `project_id` is picked up when not configured.
- `test_translate_batches_at_128` — 200 inputs → 2 `translate_text` calls.
- `test_translate_preserves_order_and_empty_strings` — same shape as DeepL.

### Rendering — `tests/providers/rendering/`

`test_layout.py` (pure math, the bulk of coverage):

- `test_word_wrap_simple` — two-words-per-line case.
- `test_word_wrap_single_long_word` — overflow path.
- `test_binary_search_picks_largest_fit` — size 32 fits, 33 doesn't → returns 32.
- `test_fit_clamps_to_min_size` — tiny box, long text → `MIN_FONT_SIZE`, no infinite loop.
- `test_fit_respects_padding` — wraps to `inner_w`, not `box_w`.

`test_neko_renderer.py`:

- `test_render_empty_translations_returns_original_image`.
- `test_render_draws_at_bbox_center` — black-on-white test image; render "HI" with black fill into a known bbox; the dark-pixel centroid lands within ±10px of bbox center.
- `test_render_skips_empty_translation_text` — whitespace-only text never reaches `draw.text` (spy).
- `test_render_uses_bundled_font_when_no_override` — resolved path lives under `neko/assets/fonts/`.
- `test_render_uses_font_hints_color_and_stroke` — supplied `FontHints` reach `ImageDraw.text` as the expected kwargs.

### Integration — extend `tests/test_integration.py`

- `test_full_pipeline_runs_with_mocked_providers` — upload image; stub DETECT/OCR; real `AOTProvider`/`DeepLTranslator`/`NekoRenderer` with their network/torch calls mocked. `POST /pages/{id}/run-all`. Assert all 5 stages in `session.artifacts` and the RENDER artifact is non-empty PNG bytes. This is the test that would have caught the original "translate/inpaint/render are stubs" gap.

### Out of test scope (intentionally)

- Live DeepL/Google API calls — behind keys, run manually pre-merge.
- Real AOT weights inference — too slow/large for CI. Architecture load + mocked-model composite covers the seams.
- Frontend Swift tests — no UI changes.

## Open questions

None for v1 scope. Future questions parked for later: contour-based bubble fitting, vertical CJK output, per-region-type font swapping, local LLM translator.
