# Google Cloud (Vertex AI) Pipeline Providers — Design

**Date:** 2026-06-10
**Status:** Approved (initial pipeline setup; logic/strategy to be tuned post-implementation)
**Branch:** `gcloud-pipeline`

## Goal

Add cloud-based providers for four pipeline stages — detect, OCR, translate,
inpaint — backed by Google Cloud Vertex AI, as a quality upgrade over the local
models. Rendering stays local (`neko-renderer`): typesetting is deterministic
drawing with no cloud quality ceiling, and it must keep honoring canvas
overrides.

Cloud providers sit **alongside** local providers in the existing registry.
Users opt in per stage via `[active_providers]`; a machine without GCP
credentials boots and runs exactly as today.

## Architecture

### SDK and auth

- One new dependency: `google-genai` (unified Vertex AI / Gemini SDK).
- Auth is **Application Default Credentials** (ADC) — no API keys in
  `secrets.toml` for these providers. Setup is `gcloud auth
  application-default login` plus a project id.
- A shared helper module `neko/providers/gcloud.py` exposes a client factory:
  `genai.Client(vertexai=True, project=..., location=...)`, plus shared
  retry and eligibility logic.

### Configuration

New `ServerConfig` fields, persisted under a `[gcloud]` TOML section:

```toml
[gcloud]
project = "my-project-id"        # optional; falls back to gcloud default project
location = "us-central1"
detect_model = "gemini-2.5-flash"
ocr_model = "gemini-2.5-flash"
translate_model = "gemini-2.5-pro"
inpaint_model = "imagen-3.0-capability-001"
```

Precedence follows the existing config chain (env > secrets > TOML >
defaults). Model names are plain config knobs so new model versions need no
code change.

### Eligibility and lifecycle

- `_provider_eligible()` in the registry gains a Vertex check: ADC resolvable
  (via `google.auth.default()`) and a project id known. Ineligible providers
  are silently skipped during `preload_with_fallback()`, exactly like keyless
  cloud translators today.
- `load()` = resolve the project via ADC + build the client (the ADC probe
  itself validates credentials; a bad project surfaces on the first real call,
  which has retry/error handling). `unload()` = drop the client. Missing ADC
  at explicit load time raises an actionable error: "run `gcloud auth
  application-default login`".
- All four providers are `ResourceType.NETWORK` (network semaphore, 8
  concurrent) and `role = "primary"`.

## Providers

### `gemini-detect` — `neko/providers/detection/gemini_detector.py`

- Sends the full page image to Gemini with `response_json_schema` forcing:
  `[{box_2d: [ymin, xmin, ymax, xmax], region_type: "bubble"|"caption"|"sfx"}]`
  where `box_2d` is normalized 0–1000 (Gemini's native box convention).
- Denormalizes boxes to pixel coordinates → `TextRegion` list. Confidence is
  fixed at 0.9 (Gemini emits no calibrated score).
- Returns `DetectionResult(regions=..., mask=None)`. The local **CTD
  segmenter and font detector keep running as auxiliaries** — they are
  role-based and independent of the primary, so inpaint still receives a
  pixel mask and render still receives font hints.

### `gemini-ocr` — `neko/providers/ocr/gemini_ocr.py`

- One call per page: all routed region crops attached as numbered image
  parts, JSON-schema output `[{index, text}]`. Transcription-only prompt
  (exact Japanese text, no translation, no commentary).
- Index-keyed schema guards against misalignment; a response whose indices
  don't cover the request raises and surfaces as a stage error.
- Confidence fixed at 1.0 (no per-token scores exposed).

### `gemini-translate` — `neko/providers/translation/gemini_translate.py`

- One call per page: full page image + numbered Japanese lines in reading
  order → JSON array of English translations, index-keyed.
- Prompt directives: use visual/story context from the page, keep character
  voice consistent, natural dialogue register, length suited to bubble
  fitting. (Honorifics/style policy becomes a config knob later — out of
  scope for v1.)
- Defaults to the `pro` model — translation is where quality matters most.

### `imagen-inpaint` — `neko/providers/inpainting/imagen_inpaint.py`

- `client.models.edit_image()` with `RawReferenceImage` (page) +
  `MaskReferenceImage` (`MASK_MODE_USER_PROVIDED`), `edit_mode =
  'EDIT_MODE_INPAINT_REMOVAL'`, PNG output.
- Mask construction reuses the same logic as the local inpainters (CTD mask
  when present, dilated region boxes otherwise) — extracted into a shared
  helper rather than duplicated.
- If Imagen returns a different resolution, resize back to source dimensions
  before returning.

## Contract change (the only one)

`TranslatorProvider.translate()` gains an optional keyword:

```python
async def translate(self, texts, *, image: bytes | None = None, progress) -> list[TranslatedText]
```

The scheduler passes `session.image` at the translate call site
(`neko/pipeline/scheduler.py`). `google-translate` and `deepl` accept and
ignore the new argument. All other stage contracts are already satisfied.

## Wiring

- Instantiate + register the four providers in the `main.py` lifespan,
  config-gated like the existing cloud translators.
- Fallback chains stay local-first so a no-GCP machine boots unchanged:
  - `DETECT`: `["rtdetr-comic", "gemini-detect"]`
  - `OCR`: `["manga-ocr", "paddleocr-vl", "gemini-ocr"]`
  - `TRANSLATE`: `["deepl", "google-translate", "gemini-translate"]`
  - `INPAINT`: `["aot", "lama", "imagen-inpaint"]`
- Web UI: no changes required. Providers appear automatically via
  `GET /config/providers`; NETWORK providers show no download step (same as
  DeepL today) and are switchable per stage from the existing settings UI.

## Error handling

- 429/503 → exponential backoff, 3 attempts (matching the cloud-translator
  pattern).
- Imagen safety-filter rejections (manga occasionally trips them) → clear
  stage error naming the cause; page untouched. The user can switch that
  stage back to `lama`/`aot` and rerun — provider switching is already
  per-stage and instant.
- Schema-mismatch responses (wrong count / bad indices from Gemini) → stage
  error, no silent partial results.
- Missing ADC → actionable error message at load time.

## Testing

- Unit tests with a mocked `genai.Client`:
  - box denormalization and pixel scaling (`gemini-detect`)
  - OCR index alignment + mismatch error path
  - translate prompt assembly + index-keyed parsing; image kwarg ignored by
    legacy translators
  - mask construction parity with local inpainters; Imagen dimension
    restoration
  - eligibility logic (no ADC → skipped at preload, error on explicit load)
- One opt-in live smoke test per provider gated behind
  `NEKO_GCLOUD_LIVE_TESTS=1` so CI never needs credentials.

## Cost ballpark

Per page, all four stages cloud: three Gemini calls (~1–3¢ with pro
translate) + one Imagen edit (~2–6¢) ≈ **5–10¢/page**.

## Out of scope (v1)

- Cloud rendering (stays local, permanently by current intent).
- Honorifics/style/glossary configuration for translation.
- Settings-UI fields for `[gcloud]` project/location (TOML-only in v1).
- Batching multiple pages per API call.
