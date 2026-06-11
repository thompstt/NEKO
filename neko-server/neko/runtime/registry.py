"""Provider registry with lazy loading and concurrent-load deduplication."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable

from neko.core.enums import PipelineStage, ProviderStatus
from neko.core.models import ProviderInfo
from neko.providers.base import BaseProvider
from neko.runtime.event_bus import EventBus

log = logging.getLogger(__name__)


ProgressCallback = Callable[[float, str], None]

# Per (stage, role) ordered fallback lists. The active provider for the
# (stage, role) pair is tried first; everything else in this list is tried
# in order. Roles with a single occupant (segmenter, font_detector, render)
# are intentionally absent — there is nothing to fall back to.
FALLBACK_ORDER: dict[tuple[PipelineStage, str], list[str]] = {
    (PipelineStage.DETECT, "primary"): ["rtdetr-comic", "gemini-detect"],
    (PipelineStage.OCR, "primary"): ["manga-ocr", "paddleocr-vl", "gemini-ocr"],
    (PipelineStage.TRANSLATE, "primary"): ["deepl", "google-translate", "gemini-translate"],
    (PipelineStage.INPAINT, "primary"): ["aot", "lama", "imagen-inpaint"],
}

# Vertex AI providers share one eligibility rule: ADC + a resolvable project.
_GCLOUD_PROVIDER_NAMES = {
    "gemini-detect", "gemini-ocr", "gemini-translate", "imagen-inpaint",
}


def _provider_eligible(provider) -> tuple[bool, str | None]:
    """Return (eligible, skip_reason) for a fallback candidate.

    Cloud providers without credentials are skipped silently —
    `preload_with_fallback` doesn't emit a model_load_error for "no
    credentials" since that's a config issue, not a load failure worth
    toasting. Anything else is eligible.
    """
    name = getattr(provider, "name", "")
    if name == "deepl" and not getattr(provider, "_api_key", None):
        return False, "DEEPL_API_KEY not configured"
    if name == "google-translate" and not getattr(provider, "_api_key", None):
        return False, "GOOGLE_API_KEY not configured"
    if name in _GCLOUD_PROVIDER_NAMES:
        from neko.providers.gcloud import vertex_eligible

        return vertex_eligible(getattr(provider, "_project", None))
    return True, None


def _throttled_progress(
    stage_value: str,
    provider_name: str,
    underlying: ProgressCallback | None,
    interval: float = 0.2,
) -> ProgressCallback:
    """Wrap *underlying* to (a) call it as before and (b) emit a throttled log.

    The progress message is logged under the ``progress_msg`` key in ``extra``
    because Python's ``logging`` reserves the ``msg`` attribute name.
    """
    last_emit: list[float] = [0.0]

    def _wrapped(frac: float, msg: str) -> None:
        if underlying is not None:
            underlying(frac, msg)
        now = time.monotonic()
        if now - last_emit[0] >= interval or frac >= 1.0:
            last_emit[0] = now
            log.info(
                "loading_progress",
                extra={
                    "event_type": "loading_progress",
                    "stage": stage_value,
                    "provider": provider_name,
                    "frac": frac,
                    "progress_msg": msg,
                },
            )

    return _wrapped


class ProviderRegistry:
    def __init__(self, event_bus: EventBus) -> None:
        self._providers: dict[PipelineStage, dict[str, BaseProvider]] = {}
        self._active: dict[PipelineStage, str] = {}
        self._loading: dict[str, asyncio.Event] = {}
        self._event_bus = event_bus
        # Optional ModelRegistry attached post-construction (the model
        # registry is created later in app startup). Used by list_providers()
        # to surface model_ids per provider.
        self._model_registry = None  # type: ignore[assignment]

    def attach_model_registry(self, model_registry) -> None:
        """Late-bind the ModelRegistry so list_providers can resolve repos."""
        self._model_registry = model_registry

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(self, provider: BaseProvider) -> None:
        """Add a provider to the registry under its stage."""
        stage = provider.stage
        self._providers.setdefault(stage, {})[provider.name] = provider

    async def set_active(self, stage: PipelineStage, name: str) -> None:
        """Set the active provider for *stage*.

        If a different provider was previously active for this stage and is
        loaded, it is unloaded before the new one is activated. Setting the
        same name twice is a no-op (no unload).

        Raises:
            KeyError: if *name* is not registered for *stage*.
        """
        if name not in self._providers.get(stage, {}):
            raise KeyError(
                f"Provider '{name}' is not registered for stage '{stage}'"
            )
        prev_name = self._active.get(stage)
        self._active[stage] = name
        if prev_name and prev_name != name:
            prev = self._providers[stage].get(prev_name)
            if prev is not None and prev.is_loaded:
                log.info("Unloading provider '%s' for stage '%s'", prev_name, stage.value)
                await prev.unload()
                log.info("Unloaded provider '%s'", prev_name)

    # ------------------------------------------------------------------
    # Retrieval
    # ------------------------------------------------------------------

    def get_active_name(self, stage: PipelineStage) -> str | None:
        """Return the name of the active provider for *stage*, or None."""
        return self._active.get(stage)

    def get(self, stage: PipelineStage) -> BaseProvider | None:
        """Return the active provider for *stage* only if it is already loaded."""
        name = self._active.get(stage)
        if name is None:
            return None
        provider = self._providers.get(stage, {}).get(name)
        if provider is None or not provider.is_loaded:
            return None
        return provider

    async def get_or_load(
        self,
        stage: PipelineStage,
        progress_callback: ProgressCallback | None = None,
    ) -> BaseProvider:
        """Return the active provider, loading it first if necessary.

        Concurrent callers for the same provider deduplicate via an
        asyncio.Event so that ``provider.load()`` is only called once.

        Publishes ``model_loading`` before loading and ``model_loaded``
        after loading completes.
        """
        name = self._active.get(stage)
        if name is None:
            raise KeyError(f"No active provider set for stage '{stage}'")

        provider = self._providers.get(stage, {}).get(name)
        if provider is None:
            raise KeyError(
                f"Provider '{name}' not found for stage '{stage}'"
            )

        if provider.is_loaded:
            log.debug("Provider '%s' for stage '%s' already loaded", name, stage.value)
            return provider

        load_key = f"{stage.value}:{name}"

        if load_key in self._loading:
            log.info("Provider '%s' already loading, waiting...", name)
            await self._loading[load_key].wait()
            return provider

        log.info("Loading provider '%s' for stage '%s'...", name, stage.value)
        done_event = asyncio.Event()
        self._loading[load_key] = done_event

        wrapped_progress = _throttled_progress(stage.value, name, progress_callback)

        try:
            log.info(
                "model_loading",
                extra={
                    "event_type": "model_loading",
                    "stage": stage.value,
                    "provider": name,
                },
            )
            await self._event_bus.publish(
                "model_loading",
                {"stage": stage.value, "provider": name},
            )

            start = time.perf_counter()
            await provider.load(wrapped_progress)
            duration_ms = (time.perf_counter() - start) * 1000.0

            log.info(
                "model_loaded",
                extra={
                    "event_type": "model_loaded",
                    "stage": stage.value,
                    "provider": name,
                    "duration_ms": duration_ms,
                },
            )
            await self._event_bus.publish(
                "model_loaded",
                {"stage": stage.value, "provider": name},
            )
        finally:
            done_event.set()
            self._loading.pop(load_key, None)

        return provider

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
            if provider.is_loaded:
                # Already loaded (e.g., from a prior preload). Adopt as
                # active for primary role; do not re-emit model_loaded
                # (the UI already saw it).
                if role == "primary":
                    self._active[stage] = provider.name
                log.info(
                    "preload: provider '%s' already loaded for (%s, %s)",
                    provider.name, stage.value, role,
                )
                return provider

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

    async def load_provider(
        self,
        stage: PipelineStage,
        name: str,
        progress_callback: ProgressCallback | None = None,
    ) -> BaseProvider:
        """Load a specific provider into memory.

        For primary role, this also makes the provider the active one for
        its stage (unloading the previously-active primary if needed). For
        non-primary roles (segmenter, font_detector, etc.) this just loads
        — the active dict is not touched, since aux providers always run
        as part of the stage and don't compete for a single slot.

        Concurrent callers for the same (stage, name) deduplicate via an
        asyncio.Event. Emits `model_loading` / `model_loaded` /
        `model_load_error` on the event bus.
        """
        providers_for_stage = self._providers.get(stage, {})
        if name not in providers_for_stage:
            raise KeyError(
                f"Provider '{name}' is not registered for stage '{stage}'"
            )
        provider = providers_for_stage[name]
        role = getattr(provider, "role", "primary")

        if role == "primary" and self._active.get(stage) != name:
            # set_active handles unloading any previously-active primary.
            await self.set_active(stage, name)

        if provider.is_loaded:
            return provider

        load_key = f"{stage.value}:{name}"
        if load_key in self._loading:
            await self._loading[load_key].wait()
            return provider

        done_event = asyncio.Event()
        self._loading[load_key] = done_event
        wrapped = _throttled_progress(stage.value, name, progress_callback)
        try:
            await self._event_bus.publish(
                "model_loading", {"stage": stage.value, "provider": name},
            )
            start = time.perf_counter()
            await provider.load(wrapped)
            duration_ms = (time.perf_counter() - start) * 1000.0
            log.info(
                "model_loaded",
                extra={
                    "event_type": "model_loaded",
                    "stage": stage.value,
                    "provider": name,
                    "duration_ms": duration_ms,
                },
            )
            await self._event_bus.publish(
                "model_loaded", {"stage": stage.value, "provider": name},
            )
        except Exception as exc:
            await self._event_bus.publish("model_load_error", {
                "stage": stage.value,
                "provider": name,
                "error": f"{type(exc).__name__}: {exc}",
            })
            raise
        finally:
            done_event.set()
            self._loading.pop(load_key, None)
        return provider

    def start_background_load(self, stage: PipelineStage) -> None:
        """Schedule a background load for the active provider of *stage*.

        The task runs unawaited; if `provider.load()` raises, the failure
        would otherwise be invisible to callers that already received 202.
        Catch any exception here and emit a `model_load_error` event so
        the client can clear its loading state and surface a message.
        """
        async def _load_with_error_event() -> None:
            try:
                await self.get_or_load(stage)
            except Exception as exc:
                name = self._active.get(stage) or "unknown"
                log.error("Failed to load provider '%s' for stage '%s': %s", name, stage.value, exc)
                await self._event_bus.publish("model_load_error", {
                    "stage": stage.value,
                    "provider": name,
                    "error": f"{type(exc).__name__}: {exc}",
                })
                raise

        asyncio.create_task(_load_with_error_event())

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

        fallback_names = FALLBACK_ORDER.get((stage, role))
        if fallback_names is not None:
            for name in fallback_names:
                if name in seen:
                    continue
                provider = providers_for_stage.get(name)
                if provider is None:
                    continue
                if getattr(provider, "role", "primary") != role:
                    continue
                seen.add(name)
                yield provider
        else:
            # Role not in FALLBACK_ORDER (e.g. segmenter, font_detector) —
            # yield all registered providers with this role that weren't
            # already yielded via the active path.
            for name, provider in providers_for_stage.items():
                if name in seen:
                    continue
                if getattr(provider, "role", "primary") != role:
                    continue
                seen.add(name)
                yield provider

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    def list_names(self, stage: PipelineStage) -> list[str]:
        """Return the names of all providers registered for *stage*."""
        return list(self._providers.get(stage, {}).keys())

    def get_registered(self, stage: PipelineStage, name: str) -> BaseProvider | None:
        """Return the provider registered under *stage* with *name*, regardless
        of load state. Returns None if no such provider is registered.

        Use this for snapshots that need to inspect any registered provider
        (loaded or not), e.g., the startup banner. Use ``get(stage)`` instead
        if you need the active, loaded provider.
        """
        return self._providers.get(stage, {}).get(name)

    def get_auxiliaries(self, stage: PipelineStage) -> list[BaseProvider]:
        """Return all non-primary providers registered for *stage*."""
        providers = self._providers.get(stage, {})
        return [p for p in providers.values() if getattr(p, "role", "primary") != "primary"]

    def list_providers(self) -> list[ProviderInfo]:
        """Return ProviderInfo for every registered provider."""
        # Build a repo_id -> [model_id] index once. Providers may share repos
        # (e.g. CTDSegmenter and a future variant), so this is a list.
        repo_index: dict[str, list[str]] = {}
        if self._model_registry is not None:
            for entry in self._model_registry.list_all():
                repo_index.setdefault(entry.repo_id, []).append(entry.id)

        infos: list[ProviderInfo] = []
        for stage, providers in self._providers.items():
            for name, provider in providers.items():
                if provider.is_loaded:
                    status = ProviderStatus.READY
                elif f"{stage.value}:{name}" in self._loading:
                    status = ProviderStatus.LOADING
                else:
                    status = ProviderStatus.NOT_LOADED
                model_ids: list[str] = []
                for repo in getattr(type(provider), "HF_REPOS", []) or []:
                    model_ids.extend(repo_index.get(repo, []))
                infos.append(
                    ProviderInfo(
                        name=name,
                        stage=stage,
                        role=getattr(provider, "role", "primary"),
                        resource_type=provider.resource_type,
                        status=status,
                        model_ids=model_ids,
                    )
                )
        return infos
