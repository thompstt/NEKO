# neko-server

FastAPI backend for the NEKO manga translation pipeline. Detects text bubbles,
OCRs the Japanese, translates, inpaints, and renders the translated panel.

## Installation

`neko-server` spawns `llama-cpp`'s native `llama-server` binary to serve the
PaddleOCR-VL multimodal model (the Python wrapper `llama-cpp-python` lacks an
Ernie-VL chat handler and silently drops image input). The binary must be on
`PATH` before `neko serve` starts.

Run the setup utility first:

```bash
cd neko-server
python scripts/setup_llama_cpp.py
```

It detects your OS, CPU architecture, and GPU vendor, and prints the right
install command for your host. Re-run with `--apply` to execute (when the
recommendation is a single shell command, e.g. `brew install llama.cpp`).

### Install matrix

| Host | Install | Notes |
|---|---|---|
| Apple Silicon Mac (M1–M4) | `brew install llama.cpp` | Homebrew bottle ships Metal. |
| Intel Mac, AMD discrete GPU | `brew install llama.cpp` | CPU backend. Metal on AMD is broken ([llama.cpp#19563](https://github.com/ggml-org/llama.cpp/issues/19563)) at the engine level. For AMD GPU acceleration, build from source with Vulkan + MoltenVK. |
| Windows + NVIDIA GPU | Download CUDA prebuilt from [llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases/latest) (`llama-*-bin-win-cuda-*-x64.zip`), extract, add to `PATH`. | Match the archive's CUDA suffix to your installed toolkit. |
| Windows + AMD/Intel GPU | Download Vulkan prebuilt from releases (`llama-*-bin-win-vulkan-x64.zip`). | Requires Vulkan runtime. |
| Windows, CPU-only | Download CPU prebuilt from releases (`llama-*-bin-win-cpu-x64.zip`). | Adequate for testing. |
| Linux + NVIDIA GPU | Download CUDA prebuilt from releases (`llama-*-bin-ubuntu-x64-cuda-*.zip`), or build with `cmake -B build -DGGML_CUDA=ON && cmake --build build --config Release`. | |
| Linux + AMD/Intel GPU | Download Vulkan prebuilt from releases. | Requires Vulkan SDK. |

Verify before continuing:

```bash
llama-server --version    # should print a version line, e.g. "version: 9110 (...)"
```

Then install the project:

```bash
pip install -e ".[dev]"
```

If OCR responses look like canned hallucinations (every region returning the
same string), `llama-server` is probably outdated and predates Ernie-VL mtmd
support. Update via `brew upgrade llama.cpp` or grab a newer release archive.

## Running

```bash
neko serve --reload
```

Add `--verbose` (or `-v`) for HTTP access logs, debug output, and the
llama-server subprocess stream. Use `--port 9000`, `--host 127.0.0.1`, or
`--config path/to/neko-config.toml` to override defaults.

The bare uvicorn command still works (without the banner / styled logs):

```bash
uvicorn neko.main:create_app --factory --reload --port 8080
```

## OCR providers

Two providers are registered; the active one is picked in `neko-config.toml`
under `[active_providers].ocr`.

| Provider | Default | Model | Runtime | CPU speed/region | Strengths |
|---|---|---|---|---|---|
| `manga-ocr` | ✅ | `kha-white/manga-ocr-base` (~110M params, via `onnx-community/manga-ocr-base-ONNX`) | In-process ONNX (`optimum.onnxruntime`, beam search) | ~0.3 s | Purpose-built for Japanese manga bubbles; runs anywhere `onnxruntime` does, no GPU required |
| `paddleocr-vl` | — | `PaddlePaddle/PaddleOCR-VL-1.5-GGUF` (~700 MB, LM + vision mmproj) | Subprocess `llama-server` from `llama.cpp` (mtmd multimodal) | ~50 s | General document VLM; layout, formulas, multi-language, non-manga text |

First use of either downloads its model files on-demand; second-and-later
loads are cached under `model_cache_dir` (defaults to `~/.neko/models`).

### Optional: Google Cloud (Vertex AI) providers

`gemini-detect`, `gemini-ocr`, `gemini-translate`, and `imagen-inpaint` run the
pipeline stages on Vertex AI. They authenticate with Application Default
Credentials — no API key:

````bash
gcloud auth application-default login
````

Optionally set the project and models in `neko-config.toml`:

````toml
[gcloud]
project = "my-project-id"     # falls back to the ADC default project
location = "us-central1"
translate_model = "gemini-2.5-pro"
````

Then pick the providers per stage in Settings (or `[active_providers]`).
Without ADC the providers stay registered but are skipped at startup.

## Tests

```bash
pytest                                    # default run, excludes slow tests
pytest -m slow                            # run opt-in integration tests
pytest tests/test_providers -v            # provider-level unit tests only
```

## Configuration

- `neko-config.toml` — server preferences (cache dirs, concurrency, active providers).
- `.env` — secrets: `DEEPL_API_KEY`, `NEKO_AUTH_TOKEN`.
