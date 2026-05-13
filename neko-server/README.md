# neko-server

FastAPI backend for the NEKO manga translation pipeline. Detects text bubbles,
OCRs the Japanese, translates, inpaints, and renders the translated panel.

## Installation

`neko-server` depends on `llama-cpp-python`, which is platform-sensitive — the
same `pip install` command does **not** work everywhere. The bundled
`llama-server` binary is what the OCR provider spawns at runtime, so getting
the right build matters even though Python code never touches the C library
directly.

Run the setup utility first:

```bash
cd neko-server
python scripts/setup_llama_cpp.py
```

It detects your OS, CPU architecture, and GPU vendor, and prints the right
install command for your host. Re-run with `--apply` to execute it after a
confirmation prompt.

### Install matrix

| Host | Install command | Notes |
|---|---|---|
| Apple Silicon Mac (M1–M4) | `CMAKE_ARGS="-DGGML_METAL=on" pip install llama-cpp-python` | Native Metal kernels. |
| Intel Mac, AMD discrete GPU | `pip install llama-cpp-python` | CPU-only safe default. Metal on AMD is broken ([llama.cpp#19563](https://github.com/ggml-org/llama.cpp/issues/19563)). For AMD GPU acceleration, install Vulkan SDK + MoltenVK and use `CMAKE_ARGS="-DGGML_VULKAN=on" pip install llama-cpp-python`. |
| Windows + NVIDIA GPU | `pip install llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cu124/` | Pre-built CUDA wheel. Swap `cu124` for `cu121` if your CUDA toolkit is older. |
| Windows + AMD/Intel GPU | `set CMAKE_ARGS=-DGGML_VULKAN=on && pip install llama-cpp-python` | Requires Vulkan SDK. |
| Windows, CPU-only | `pip install llama-cpp-python` | PyPI pre-built wheel. |
| Linux + NVIDIA GPU | `pip install llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cu124/` | Pre-built CUDA wheel. |
| Linux + AMD/Intel GPU | `CMAKE_ARGS="-DGGML_VULKAN=on" pip install llama-cpp-python` | Requires Vulkan SDK. |

After installing `llama-cpp-python`, install the project:

```bash
pip install -e ".[dev]"
```

If the server logs `PaddleOCR-VL running on CPU (no GPU backend compiled in)`
on first OCR model load, the install picked a CPU-only build — re-install
`llama-cpp-python` with one of the GPU build flags above if you want
acceleration.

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

The OCR stage downloads `PaddleOCR-VL-1.5.gguf` and `PaddleOCR-VL-1.5-mmproj.gguf`
from `PaddlePaddle/PaddleOCR-VL-1.5-GGUF` on first use (~700MB) and spawns a
local `llama-server` subprocess to serve it.

## Tests

```bash
pytest                                    # default run, excludes slow tests
pytest -m slow                            # run opt-in integration tests
pytest tests/test_providers -v            # provider-level unit tests only
```

## Configuration

- `neko-config.toml` — server preferences (cache dirs, concurrency, active providers).
- `.env` — secrets: `DEEPL_API_KEY`, `GOOGLE_VISION_API_KEY`, `STABILITY_API_KEY`, `NEKO_AUTH_TOKEN`.
