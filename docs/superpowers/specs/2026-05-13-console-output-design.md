# Console Output & Server CLI — Design

## Goal

Replace uvicorn's stock startup/runtime console output with a styled, scannable, intentional log stream backed by the `rich` library. Wrap the server in a `neko serve` CLI command so the startup banner, log handlers, and verbose flag are configured before uvicorn boots. Provide one verbose mode that surfaces HTTP access logs, library debug logs, full tracebacks, and the llama-server subprocess stream.

## Non-goals

- Live dashboard / Rich Live. Default is a scrolling event log so terminal copy-paste and `tail -f` workflows stay normal.
- Verbosity levels beyond default and `--verbose`. No `-vv`, no `--quiet`.
- Replacing uvicorn. The `neko serve` command calls `uvicorn.run(...)` programmatically; bare `uvicorn neko.main:create_app --factory` still works (just without the banner).
- Structured/JSON log output for parsing by external tools.
- Log file output / rotation. Stdout only.

## Constraints

- Pipeline stages already publish events to `EventBus` for the SSE channel. The console must not replace this — it observes the same state transitions through stdlib `logging` so SSE clients keep getting events unchanged.
- The `llama_cpp.server` subprocess in `paddle_ocr_vl.py` fills its OS pipe buffer (~64KB) and deadlocks if its stdout isn't drained continuously. The existing code documents this at lines 131-137. Any change to piping must preserve continuous drainage.
- Colors and box-drawing characters must auto-disable on non-TTY output (pipe to file, `tee`, CI logs). Rich detects this automatically — we rely on that.
- No new dependencies beyond `rich>=13`.

## Architecture

```
        neko serve --verbose --reload
                │
                ▼
        neko/cli.py:main
                │
                ├─► console.install_logging(verbose) ──► RichHandler (stdlib root logger)
                │                                            ▲
                ├─► console.print_banner(config, providers)  │
                │                                            │ all log.info/warning/exception
                │                                            │ from neko.* and uvicorn.*
                ▼                                            │
        uvicorn.run(app, ...)                                │
                │                                            │
                ▼                                            │
        app factory lifespan                                 │
        (registers providers, creates scheduler) ────────────┘
                │
                ▼
        runtime: scheduler / registry / providers
                emit log.info(...) at state transitions
                EventBus.publish(...) for SSE clients (unchanged)
                │
                ▼
        ctrl-c → uvicorn.run returns
                │
                ▼
        console.print_shutdown()
```

The console layer is a thin observer: it sits on the root logger and renders. The pipeline code knows nothing about Rich.

## File map

### Server (added)
- `neko/cli.py` — argparse `neko serve` entrypoint
- `neko/console.py` — Rich handler, banner, shutdown line, event formatters
- `tests/test_console.py` — unit tests for formatters and verbosity filtering

### Server (modified)
- `neko/main.py` — delete the dead `if __name__ == "__main__"` block (lines 178-181)
- `neko/runtime/registry.py` — add `log.info` at model_loading/model_loaded points (alongside existing EventBus publishes)
- `neko/pipeline/scheduler.py` — add `log.info` for stage start/end with `extra={"stage": ..., "page_id": ..., "duration_ms": ...}`, and one `log.info` for page completion in `run_all`
- `neko/providers/ocr/paddle_ocr_vl.py` — change `create_subprocess_exec(*argv)` to use `stdout=PIPE, stderr=STDOUT` and add a drain task; emit one synthesized `log.info("ocr-server ready")` on readiness
- `pyproject.toml` — add `rich>=13` to deps, add `[project.scripts] neko = "neko.cli:main"`
- `README.md` — replace the `uvicorn ...` invocation with `neko serve --reload`; note that bare uvicorn still works (no banner)

### Client
No changes. The SwiftUI frontend talks to the server over HTTP and SSE — neither is affected.

## CLI surface

```
neko serve [--host HOST] [--port PORT] [--reload] [--verbose/-v] [--config PATH]
```

Defaults come from `neko-config.toml` (host, port). CLI flags override TOML. `--reload` is off by default; turn it on for development. `--verbose` enables the verbose policy below.

The `neko` command stub in `pyproject.toml` is the only thing registered — only one subcommand (`serve`) exists today. Future commands (`neko download`, `neko reset`, etc.) can be added without restructuring.

## Visual design

### Startup banner

```
╭──────────────────────────────────────────────╮
│  NEKO Server  ·  v0.1.0                      │
│  http://0.0.0.0:8080                         │
╰──────────────────────────────────────────────╯

  Providers
   detect      ●  rtdetr-comic       ready
   ocr         ○  paddleocr-vl       not loaded
   translate   ●  deepl              ready
   inpaint     ○  lama                not loaded
   render      ●  neko-renderer      ready

  Listening on http://0.0.0.0:8080
  Press Ctrl+C to stop.
```

The provider table reflects the registry state after lifespan startup completes. Two status values, derived directly from `provider.is_loaded`:
- `ready` — `provider.is_loaded` is True (filled-circle `●` icon)
- `not loaded` — `provider.is_loaded` is False, will load lazily on first use (open-circle `○` icon)

Prereq validation (e.g., "deepl is configured but the API key is missing") is out of scope for this design — that's a `validate()` method on the provider base class and a separate feature. When a misconfigured provider eventually loads, the error surfaces through the standard `✗` error path.

### Runtime event lines

Format: `<icon> <type 10ch>  <subject 20ch>  <duration 8ch>  <detail>`

```
→  POST /pages                  page_a83f · 1.2 MB
○  loading paddleocr-vl       ████████░░░░  62%
●  loaded  paddleocr-vl       4.2 s
▶  DETECT     page_a83f         142 ms  9 regions
▶  OCR        page_a83f         3.1 s   9 texts
▶  TRANSLATE  page_a83f         412 ms  deepl
▶  INPAINT    page_a83f         2.0 s
▶  RENDER     page_a83f         180 ms
✓  page_a83f complete           6.0 s total
```

### Icon vocabulary

```
→   request received           ●   loaded / ready
▶   stage executed             ○   loading / not loaded
✓   page complete              ✗   error
─   section separator
```

### Color policy

Accents only, never full-line colored:
- `→` cyan, `▶` blue, `✓` green, `✗` red, `●` green, `○` yellow
- Durations and timestamps dim
- Subject column (`page_a83f`, provider name) default color so it copy-pastes cleanly

### Duration format
- Under 1000 ms: `<n> ms`
- 1.0–99.9 s: `<n.n> s`
- 100 s+: `<n> s`

### Page ID display

Truncate to the first segment of the UUID (8 chars), e.g. `page_a83fbc12` → `page_a83f`. Full IDs are in `extra` for verbose mode.

### Shutdown line

```
─────────────────────────────────────────
  NEKO Server stopped.   uptime 14:32:01
```

One line, no panel. Uptime is `time.monotonic()` captured before `uvicorn.run`.

## Verbosity policy

| Source | Default | `--verbose` |
|---|---|---|
| Startup banner | shown | shown |
| Stage events, model loads, page complete | shown | shown |
| Errors (one-line: type + message + last frame) | shown | shown |
| Errors — full traceback panel | hidden | shown |
| HTTP access — GET | hidden | one line per request |
| HTTP access — POST/PUT/DELETE | one line | one line |
| HTTP access — SSE / poll routes (`/events`, `/pages/{id}/status`) | hidden | hidden (always — they spam) |
| `log.debug` from any neko module | hidden | shown |
| Model load progress percent | live progress bar | live progress bar + per-step `log.debug` |
| `httpx`, `httpcore`, `huggingface_hub` library logs | WARNING+ | INFO+ |
| llama-server subprocess output | one summary line ("started", "ready", "exited") | prefixed line per stderr write |

## Event sources

Pipeline stage transitions are emitted at these existing code points; each gets one new `log.info(...)` line with structured `extra`:

| Event | File / function | `extra` keys |
|---|---|---|
| `request received` | `RichHandler` filter of `uvicorn.access` records | `method`, `path`, `client` |
| `model_loading` | `runtime/registry.py:get_or_load` (already publishes to EventBus) | `stage`, `provider` |
| `loading_progress` | The existing `progress_callback` in `get_or_load`, throttled to 200ms | `stage`, `provider`, `frac`, `msg` |
| `model_loaded` | `runtime/registry.py:get_or_load` after `provider.load()` returns | `stage`, `provider`, `duration_ms` |
| `stage.complete` | `pipeline/scheduler.py:run_stage` after `_dispatch` returns | `stage`, `page_id`, `duration_ms`, `detail` |
| `page.complete` | `pipeline/scheduler.py:run_all` after the loop finishes | `page_id`, `duration_ms` |
| Errors | Existing `log.warning` / `log.exception` in providers, scheduler, registry | (whatever the existing call already passes) |

The console layer never reads from `EventBus`. Stage events flow to SSE through `EventBus` (unchanged) and to the console through `logging`. Two channels, no coupling.

## RichHandler design

A `NekoRichHandler(RichHandler)` subclass in `neko/console.py` overrides `render` to:

1. Inspect `record.extra` for known structured keys (`stage`, `page_id`, `duration_ms`, etc.)
2. If present, format as a column-aligned event line with the appropriate icon
3. If absent, fall back to a plain `level · logger · message` line with dim timestamp
4. For records with `exc_info`, render the exception block (last-frame-only in default, full traceback panel in verbose)

`install_logging(verbose: bool)` configures:
- Removes existing handlers on the root logger
- Installs `NekoRichHandler` as the sole root handler
- Sets logger levels per the verbosity table above (uvicorn.access, httpx, httpcore, huggingface_hub, neko.*)
- Calls `logging.captureWarnings(True)` so warnings render through the same path

## Subprocess piping

`neko/providers/ocr/paddle_ocr_vl.py` currently uses inherited stdio to prevent the pipe-buffer deadlock documented in its comments. We change to `PIPE` and add a drain task that consumes continuously:

```python
async def _drain_subprocess(proc, label="ocr-server"):
    log = logging.getLogger(f"neko.subprocess.{label}")
    async for raw in proc.stdout:
        line = raw.decode("utf-8", errors="replace").rstrip()
        if line:
            log.debug("[%s] %s", label, line)
```

- `stderr=STDOUT` merges streams so one drain task handles both
- The async iterator over `proc.stdout` reads as fast as the subprocess writes — no buffer fills, no deadlock
- Default mode filters out the `log.debug` lines (filtered at the handler), so the subprocess output is silently consumed. Verbose mode shows each prefixed line.
- The drain task is stored on `self._drain_task` and cancelled / awaited in `provider.unload()`
- One synthesized `log.info("ocr-server ready")` is emitted after the existing readiness poll succeeds (`paddle_ocr_vl.py:152-170`), giving default mode users a single confirmation line

If the subprocess exits unexpectedly, the async iterator ends, the drain task finishes naturally, and the existing readiness poll detects `_proc.returncode is not None` and raises — that error flows through `log.exception` as today.

## Error rendering

`log.exception(msg)` calls (and any record with `exc_info`) render as:

**Default mode:**
```
✗  scheduler · DETECT failed   page_a83f
   RuntimeError: provider 'rtdetr-comic' is not loaded
   neko/pipeline/scheduler.py:115
```

Three lines: icon + context, exception type + message, last frame's `file:line`.

**Verbose mode:** Same first three lines, then Rich's full traceback panel below with source context. Uses `rich.traceback.Traceback` with `show_locals=False` (locals can leak secrets — opt-in is out of scope for this design).

## Shutdown behavior

Ctrl+C / SIGTERM is handled by uvicorn as today. Lifespan-shutdown runs through the existing path (registry / session cleanup unchanged). After `uvicorn.run(...)` returns control to `cli.py:main`, we print the shutdown line and exit 0.

If uvicorn crashes (`raise` propagates out), the shutdown line is skipped and the exception renders through `NekoRichHandler` like any other.

## Testing

- `tests/test_console.py` covers the pure formatter functions:
  - icon selection by event type
  - duration formatting (ms / s / large s)
  - page-id truncation
  - verbosity filtering (asserting that a `log.debug` record produces no output in default mode)
  - banner rendering captures a non-empty string for a representative config
- CLI smoke test: imports `neko.cli`, asserts argparse parses `--verbose --port 9000 --reload` correctly. No uvicorn boot.
- No integration test that runs the full server. The existing pytest suite is unchanged; provider/pipeline tests don't import the console layer.

## Open questions

None. Defaults and policy resolved during brainstorming.

## Out of scope (future)

- Log file output / rotation
- JSON structured output mode (for parsing)
- Per-stage timing histograms / summary on shutdown
- `--quiet` mode (errors only)
- Localization of log messages
