"""neko CLI entrypoint. See `neko serve --help`."""
from __future__ import annotations

import os
# Must be set before torch is imported anywhere
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

import argparse
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from rich.console import Console

from neko.console import install_logging, print_banner, print_shutdown


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="neko",
        description="NEKO manga translation server.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Run the HTTP server.")
    serve.add_argument("--host", default=None, help="Bind address (default from config or 0.0.0.0).")
    serve.add_argument("--port", type=int, default=None, help="Bind port (default from config or 8080).")
    serve.add_argument("--reload", action="store_true", help="Auto-reload on code changes (dev only).")
    serve.add_argument(
        "--verbose", "-v", action="store_true",
        help="Show HTTP access logs, debug output, and subprocess streams.",
    )
    serve.add_argument(
        "--config", default=None,
        help="Path to neko-config.toml (default: neko-config.toml in cwd).",
    )

    return parser


def _resolve_config_path(cli_path: str | None) -> Path | None:
    if cli_path is not None:
        return Path(cli_path)
    candidate = Path.cwd() / "neko-config.toml"
    return candidate if candidate.exists() else None


def _wrap_lifespan_with_banner(app, *, console: Console, host: str, port: int) -> None:
    """Replace ``app.router.lifespan_context`` with a wrapper that prints the
    banner after the original lifespan's startup yields control.

    This is more reliable than ``@app.on_event("startup")`` when a lifespan
    context manager is in use — Starlette skips `on_event` handlers in that
    case in some versions.
    """
    from types import SimpleNamespace
    from neko import __version__ as version

    original = app.router.lifespan_context

    @asynccontextmanager
    async def wrapped(app):
        async with original(app):
            # Original lifespan startup has completed — registry is populated.
            snapshots = []
            registry = app.state.registry
            config = app.state.config
            for stage, name in config.active_providers.items():
                provider = registry.get_registered(stage, name)
                if provider is None:
                    continue
                snapshots.append(SimpleNamespace(stage=stage.value, provider=provider))
            try:
                print_banner(
                    console,
                    host=host,
                    port=port,
                    version=version,
                    providers=snapshots,
                )
            except Exception:
                # Banner is decorative — never block startup if rendering fails.
                import logging
                logging.getLogger(__name__).exception("banner render failed")
            yield

    app.router.lifespan_context = wrapped


def _run_serve(args: argparse.Namespace) -> int:
    import uvicorn
    from neko.main import create_app
    from neko.runtime.config import ServerConfig

    config_path = _resolve_config_path(args.config)

    config_kwargs: dict = {}
    if config_path is not None:
        config_kwargs["config_path"] = config_path
    cfg = ServerConfig(**config_kwargs)

    host = args.host or cfg.host
    port = args.port or cfg.port

    install_logging(verbose=args.verbose, perf_dir=Path("~/.neko").expanduser())
    console = Console()

    if args.reload:
        os.environ["NEKO_CONFIG_PATH"] = str(config_path) if config_path else ""
        os.environ["NEKO_DISPLAY_HOST"] = host
        os.environ["NEKO_DISPLAY_PORT"] = str(port)
        os.environ["NEKO_VERBOSE"] = "1" if args.verbose else "0"
        app_target = "neko.cli:_reload_factory"
        factory = True
    else:
        app = create_app(config_path=config_path)
        _wrap_lifespan_with_banner(app, console=console, host=host, port=port)
        app_target = app
        factory = False

    console.print(f"  Starting neko-server on http://{host}:{port} ...")
    start = time.monotonic()
    reload_kwargs: dict = {}
    if args.reload:
        neko_pkg_dir = str(Path(__file__).resolve().parent)
        reload_kwargs["reload_dirs"] = [neko_pkg_dir]
        reload_kwargs["reload_excludes"] = [
            "*.pyc",
            "__pycache__",
            ".git",
            ".DS_Store",
        ]
    try:
        uvicorn.run(
            app_target,
            host=host,
            port=port,
            reload=args.reload,
            factory=factory,
            log_config=None,
            access_log=True,
            **reload_kwargs,
        )
    except KeyboardInterrupt:
        pass
    finally:
        uptime = time.monotonic() - start
        print_shutdown(console, uptime_seconds=uptime)

    return 0


def _reload_factory():
    """Factory imported by uvicorn workers in --reload mode.

    Each reload spawns a fresh worker that re-imports this module, so we
    re-install logging and re-wrap the lifespan here.
    """
    from neko.main import create_app
    cp = os.environ.get("NEKO_CONFIG_PATH") or None
    host = os.environ.get("NEKO_DISPLAY_HOST", "0.0.0.0")
    port = int(os.environ.get("NEKO_DISPLAY_PORT", "8080"))
    verbose = os.environ.get("NEKO_VERBOSE", "0") == "1"

    install_logging(verbose=verbose, perf_dir=Path("~/.neko").expanduser())
    console = Console()
    app = create_app(config_path=Path(cp) if cp else None)
    _wrap_lifespan_with_banner(app, console=console, host=host, port=port)
    return app


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "serve":
        return _run_serve(args)
    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
