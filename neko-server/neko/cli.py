"""neko CLI entrypoint. See `neko serve --help`."""
from __future__ import annotations

import argparse
import os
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


def _run_serve(args: argparse.Namespace) -> int:
    # Implementation completed in Task 6 (banner wiring needs the
    # wrapped-lifespan approach added there). For now, the CLI just runs
    # uvicorn with our logging installed.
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

    install_logging(verbose=args.verbose)
    console = Console()

    if args.reload:
        os.environ["NEKO_CONFIG_PATH"] = str(config_path) if config_path else ""
        app_target = "neko.cli:_reload_factory"
        factory = True
    else:
        app = create_app(config_path=config_path)
        app_target = app
        factory = False

    console.print(f"  Starting neko-server on http://{host}:{port} ...")
    start = time.monotonic()
    try:
        uvicorn.run(
            app_target,
            host=host,
            port=port,
            reload=args.reload,
            factory=factory,
            log_config=None,
            access_log=True,
        )
    except KeyboardInterrupt:
        pass
    finally:
        uptime = time.monotonic() - start
        print_shutdown(console, uptime_seconds=uptime)

    return 0


def _reload_factory():
    """Factory imported by uvicorn workers in --reload mode.

    Banner wiring is added in Task 6. For now this just creates the app.
    """
    from neko.main import create_app
    cp = os.environ.get("NEKO_CONFIG_PATH") or None
    return create_app(config_path=Path(cp) if cp else None)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "serve":
        return _run_serve(args)
    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
