"""Shared helpers for Google Cloud (Vertex AI) providers.

All gcloud providers authenticate via Application Default Credentials —
``gcloud auth application-default login`` — not API keys. The project is
taken from ``[gcloud].project`` in neko-config.toml, falling back to the
ADC default project.
"""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Awaitable, Callable

if TYPE_CHECKING:
    from google import genai

ADC_HELP = (
    "Google Cloud credentials not available — run "
    "`gcloud auth application-default login` and set [gcloud].project "
    "in neko-config.toml (or rely on the ADC default project)"
)

RETRYABLE_CODES = {429, 500, 503, 504}


def resolve_project(configured: str | None) -> str | None:
    """Return the GCP project to use: explicit config first, ADC default second."""
    if configured:
        return configured
    try:
        import google.auth

        _, project = google.auth.default()
        return project
    except Exception:
        # google.auth raises several unrelated exception types
        # (DefaultCredentialsError, TransportError, OSError...) — keep broad.
        return None


def vertex_eligible(configured_project: str | None) -> tuple[bool, str | None]:
    """Return (eligible, skip_reason) for preload eligibility checks."""
    try:
        import google.auth

        _, adc_project = google.auth.default()
    except Exception:
        # google.auth raises several unrelated exception types
        # (DefaultCredentialsError, TransportError, OSError...) — keep broad.
        return False, "Google Cloud ADC not configured"
    if not (configured_project or adc_project):
        return False, "No Google Cloud project configured"
    return True, None


def make_client(project: str, location: str) -> "genai.Client":
    from google import genai  # deferred — ~1s import, only paid when a gcloud provider loads

    return genai.Client(vertexai=True, project=project, location=location)


def sniff_mime(data: bytes) -> str:
    """JPEG or PNG — the only formats page sessions store."""
    return "image/jpeg" if data[:3] == b"\xff\xd8\xff" else "image/png"


async def with_retry(
    fn: Callable[[], Awaitable[Any]],
    *,
    attempts: int = 3,
    base_delay: float = 1.0,
) -> Any:
    """Await ``fn()``, retrying transient API errors with exponential backoff."""
    from google.genai import errors  # full SDK already loaded by make_client by the time retries run; no-op sys.modules hit

    for attempt in range(attempts):
        try:
            return await fn()
        except errors.APIError as exc:
            if exc.code not in RETRYABLE_CODES or attempt == attempts - 1:
                raise
            await asyncio.sleep(base_delay * (2**attempt))
    raise RuntimeError("unreachable")  # pragma: no cover
