"""Tests for neko.cli argparse parsing. No uvicorn boot."""
import pytest

from neko.cli import build_parser


def test_serve_with_defaults():
    parser = build_parser()
    args = parser.parse_args(["serve"])
    assert args.command == "serve"
    assert args.host is None       # falls back to config / 0.0.0.0
    assert args.port is None       # falls back to config / 8080
    assert args.reload is False
    assert args.verbose is False
    assert args.config is None


def test_serve_overrides():
    parser = build_parser()
    args = parser.parse_args([
        "serve", "--host", "127.0.0.1", "--port", "9090",
        "--reload", "--verbose", "--config", "/tmp/conf.toml",
    ])
    assert args.host == "127.0.0.1"
    assert args.port == 9090
    assert args.reload is True
    assert args.verbose is True
    assert args.config == "/tmp/conf.toml"


def test_serve_short_verbose_flag():
    parser = build_parser()
    args = parser.parse_args(["serve", "-v"])
    assert args.verbose is True


def test_no_command_exits():
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([])
