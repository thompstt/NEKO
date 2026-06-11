"""Pipeline scheduler: dependency-checked, semaphore-guarded stage execution."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence
from contextlib import AsyncExitStack
from typing import Any, Callable

import numpy as np

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import DetectionResult, FontHints, RecognizedText, TextRegion
from neko.pipeline.session import SessionManager
from neko.pipeline.reading_order import sort_for_reading
from neko.providers.base import ProgressCallback, SegmenterProvider, FontDetectorProvider
from neko.pipeline.stage_progress import StageProgressAggregator, stage_progress_config
from neko.runtime.perf import (
    PhaseRecorder,
    new_run_id,
    reset_recorder,
    set_recorder,
)
from neko.runtime.event_bus import EventBus
from neko.runtime.registry import ProviderRegistry

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dependency graph & ordering
# ---------------------------------------------------------------------------

STAGE_DEPENDENCIES: dict[PipelineStage, list[PipelineStage]] = {
    PipelineStage.DETECT: [],
    PipelineStage.OCR: [PipelineStage.DETECT],
    PipelineStage.TRANSLATE: [PipelineStage.OCR],
    PipelineStage.INPAINT: [PipelineStage.DETECT],
    PipelineStage.RENDER: [PipelineStage.TRANSLATE, PipelineStage.INPAINT],
}

STAGE_ORDER: list[PipelineStage] = [
    PipelineStage.DETECT,
    PipelineStage.OCR,
    PipelineStage.TRANSLATE,
    PipelineStage.INPAINT,
    PipelineStage.RENDER,
]

# Stage callback: (stage, progress 0-1, message)
StageProgressCallback = Callable[[PipelineStage, float, str], None]


class StageDependencyError(Exception):
    """Raised when a required predecessor stage has not been completed."""


# ---------------------------------------------------------------------------
# Scheduler
# ---------------------------------------------------------------------------


def _is_routed(region: TextRegion, stage_name: str, default_types: set[str]) -> bool:
    """Decide whether *region* flows through the *stage_name* stage.

    Per-region partial override (region.routing) wins; falls back to whether
    the region's type appears in the server-wide default list for the stage.
    """
    if region.routing is not None and stage_name in region.routing:
        return bool(region.routing[stage_name])
    return region.region_type.value in default_types


def _filter_regions_for_stage(
    regions: list[TextRegion],
    stage_name: str,
    default_types: list[str],
) -> list[TextRegion]:
    defaults = set(default_types)
    return [r for r in regions if _is_routed(r, stage_name, defaults)]


class PipelineScheduler:
    """Executes pipeline stages with dependency enforcement and resource semaphores."""

    def __init__(
        self,
        registry: ProviderRegistry,
        sessions: SessionManager,
        gpu: int = 1,
        cpu: int = 2,
        network: int = 8,
        ocr_region_types: list[str] | None = None,
        translate_region_types: list[str] | None = None,
        inpaint_region_types: list[str] | None = None,
        mask_cleanup_region_types: list[str] | None = None,
        mask_cleanup_dilation_px: int = 32,
        event_bus: EventBus | None = None,
    ) -> None:
        self._registry = registry
        self._sessions = sessions
        self._event_bus = event_bus
        self._semaphores: dict[ResourceType, asyncio.Semaphore] = {
            ResourceType.GPU: asyncio.Semaphore(gpu),
            ResourceType.CPU: asyncio.Semaphore(cpu),
            ResourceType.NETWORK: asyncio.Semaphore(network),
        }
        self._ocr_region_types = ocr_region_types or ["caption"]
        self._translate_region_types = translate_region_types or ["caption"]
        self._inpaint_region_types = inpaint_region_types or ["caption"]
        # None = cleanup disabled. Pass an empty list to suppress all mask;
        # pass a non-empty list to keep only mask pixels under those types.
        self._mask_cleanup_region_types = mask_cleanup_region_types
        self._mask_cleanup_dilation_px = mask_cleanup_dilation_px
        self._active_runs: dict[str, asyncio.Task[None]] = {}
        self._active_run_ids: dict[str, str] = {}
        self._batch_task: asyncio.Task[None] | None = None

    def set_region_types(self, stage: PipelineStage, types: list[str]) -> None:
        """Live-update the default region-type allow-list for a routing stage.

        Mutates the scheduler's in-process state so subsequent runs route
        regions according to the new defaults. Per-region overrides on a
        canvas region still win at runtime.
        """
        if stage == PipelineStage.OCR:
            self._ocr_region_types = list(types)
        elif stage == PipelineStage.TRANSLATE:
            self._translate_region_types = list(types)
        elif stage == PipelineStage.INPAINT:
            self._inpaint_region_types = list(types)
        else:
            raise ValueError(f"Stage '{stage}' has no region-type defaults")

    def _default_types_for(self, stage: PipelineStage) -> list[str]:
        return {
            PipelineStage.OCR: self._ocr_region_types,
            PipelineStage.TRANSLATE: self._translate_region_types,
            PipelineStage.INPAINT: self._inpaint_region_types,
        }[stage]

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _check_dependencies(self, session, stage: PipelineStage) -> None:
        missing = [
            dep
            for dep in STAGE_DEPENDENCIES[stage]
            if dep not in session.artifacts
        ]
        if missing:
            names = ", ".join(d.value for d in missing)
            raise StageDependencyError(
                f"Stage '{stage.value}' requires [{names}] to be completed first"
            )

    async def _load_if_needed(self, provider) -> None:
        if not provider.is_loaded:
            await provider.load()

    async def _run_auxiliary_segment(
        self, provider: SegmenterProvider, image: bytes, page_id: str,
        *, progress: ProgressCallback | None = None,
    ) -> np.ndarray:
        await self._load_if_needed(provider)
        return await self._run_auxiliary(
            provider, page_id, lambda: provider.segment(image, progress=progress),
        )

    async def _run_auxiliary_font(
        self,
        provider: FontDetectorProvider,
        image: bytes,
        regions: list[TextRegion],
        page_id: str,
        *, progress: ProgressCallback | None = None,
    ) -> list[FontHints]:
        await self._load_if_needed(provider)
        return await self._run_auxiliary(
            provider, page_id, lambda: provider.detect_fonts(image, regions, progress=progress),
        )

    async def _run_auxiliary(self, provider, page_id: str, call):
        """Run *call* under the provider's own recorder + semaphore; emit perf.stage."""
        recorder = PhaseRecorder()
        token = set_recorder(recorder)
        stage_start = time.perf_counter()
        semaphore = self._semaphores[provider.resource_type]
        try:
            wait_start = time.perf_counter()
            async with semaphore:
                sema_wait_ms = (time.perf_counter() - wait_start) * 1000.0
                hold_start = time.perf_counter()
                result = await call()
                sema_hold_ms = (time.perf_counter() - hold_start) * 1000.0
        finally:
            reset_recorder(token)

        stage_total_ms = (time.perf_counter() - stage_start) * 1000.0
        log.info(
            "perf.stage",
            extra={
                "event_type": "perf.stage",
                "run_id": self._active_run_ids.get(page_id, new_run_id()),
                "page_id": page_id,
                "stage": PipelineStage.DETECT.value,
                "provider": provider.name,
                "role": getattr(provider, "role", "primary"),
                "sema_wait_ms": sema_wait_ms,
                "sema_hold_ms": sema_hold_ms,
                "aux_fan_out_ms": 0.0,
                "persist_ms": 0.0,
                "stage_total_ms": stage_total_ms,
                "phases": dict(recorder.phases),
                "gpu": {
                    "peak_alloc_mb": recorder.gpu_peak_alloc_mb,
                    "peak_reserved_mb": recorder.gpu_peak_reserved_mb,
                },
                "extras": dict(recorder.extras),
            },
        )
        return result

    async def _dispatch(
        self,
        stage: PipelineStage,
        session,
        primary_progress: ProgressCallback | None = None,
    ) -> Any:
        """Call the already-loaded primary provider method for *stage*.

        Auxiliary dispatch (for DETECT) is handled separately in ``run_stage``.
        """
        provider = self._registry.get(stage)
        if provider is None:
            raise RuntimeError(f"Provider for stage '{stage.value}' is not loaded")

        if stage == PipelineStage.DETECT:
            return await provider.detect(session.image, progress=primary_progress)

        if stage == PipelineStage.OCR:
            detection: DetectionResult = session.artifacts[PipelineStage.DETECT]
            all_regions = detection.regions
            defaults = set(self._default_types_for(PipelineStage.OCR))
            mask = [_is_routed(r, "ocr", defaults) for r in all_regions]
            filtered = [r for r, m in zip(all_regions, mask) if m]
            log.info("OCR: %d/%d regions (default types: %s)", len(filtered), len(all_regions), self._ocr_region_types)

            ocr_results = await provider.recognize(session.image, filtered, progress=primary_progress)

            result_iter = iter(ocr_results)
            expanded: list[RecognizedText] = []
            for region, routed in zip(all_regions, mask):
                if routed:
                    expanded.append(next(result_iter))
                else:
                    expanded.append(RecognizedText(region=region, text="", confidence=0.0))
            return expanded

        if stage == PipelineStage.TRANSLATE:
            from neko.core.models import TranslatedText
            recognized = session.recognized_texts
            defaults = set(self._default_types_for(PipelineStage.TRANSLATE))
            mask = [_is_routed(r.region, "translate", defaults) for r in recognized]
            to_translate = [r for r, m in zip(recognized, mask) if m]
            log.info("Translate: %d/%d regions (default types: %s)", len(to_translate), len(recognized), self._translate_region_types)

            results = await provider.translate(
                to_translate, image=session.image, progress=primary_progress,
            )

            result_iter = iter(results)
            expanded_t: list[TranslatedText] = []
            for r, routed in zip(recognized, mask):
                if routed:
                    expanded_t.append(next(result_iter))
                else:
                    expanded_t.append(TranslatedText(original=r, translated_text=""))
            return expanded_t

        if stage == PipelineStage.INPAINT:
            detection = session.artifacts[PipelineStage.DETECT]
            filtered = _filter_regions_for_stage(
                detection.regions, "inpaint", self._default_types_for(PipelineStage.INPAINT)
            )
            log.info("Inpaint: %d/%d regions (default types: %s)", len(filtered), len(detection.regions), self._inpaint_region_types)
            return await provider.inpaint(
                session.image, filtered, detection.mask, progress=primary_progress,
            )

        if stage == PipelineStage.RENDER:
            image = session.cleaned_image or session.image
            edits = self._sessions.load_edits(session.id)
            overrides = edits.text_overrides if edits else None
            return await provider.render(
                image, session.translated_texts, overrides=overrides,
                progress=primary_progress,
            )

        raise ValueError(f"Unknown stage: {stage}")  # pragma: no cover

    async def _run_detect_auxiliaries(
        self,
        result: DetectionResult,
        image: bytes,
        auxiliaries: list,
        page_id: str,
        aggregator: "StageProgressAggregator | None" = None,
    ) -> DetectionResult:
        segmenter = None
        font_detector = None
        for aux in auxiliaries:
            if isinstance(aux, SegmenterProvider):
                segmenter = aux
            elif isinstance(aux, FontDetectorProvider):
                font_detector = aux

        tasks: list[asyncio.Task] = []
        task_providers: list = []
        if segmenter:
            seg_cb = aggregator.make_provider_callback(segmenter.name) if aggregator else None
            tasks.append(asyncio.create_task(
                self._run_auxiliary_segment(segmenter, image, page_id, progress=seg_cb)
            ))
            task_providers.append(segmenter)
        if font_detector:
            font_cb = aggregator.make_provider_callback(font_detector.name) if aggregator else None
            tasks.append(asyncio.create_task(
                self._run_auxiliary_font(font_detector, image, result.regions, page_id, progress=font_cb)
            ))
            task_providers.append(font_detector)

        if not tasks:
            return result

        aux_results = await asyncio.gather(*tasks, return_exceptions=True)

        mask = result.mask
        enriched_regions = list(result.regions)

        for aux_result, aux in zip(aux_results, task_providers):
            if isinstance(aux_result, Exception):
                log.warning("Auxiliary provider failed: %s", aux_result)
                if aggregator is not None:
                    aggregator.mark_provider_done(aux.name)
                continue
            if isinstance(aux_result, np.ndarray):
                mask = aux_result
            elif isinstance(aux_result, list):
                enriched_regions = _attach_font_hints(result.regions, aux_result)

        if (
            mask is not None
            and self._mask_cleanup_region_types is not None
        ):
            mask = _clean_segmenter_mask(
                mask,
                enriched_regions,
                dilation_px=self._mask_cleanup_dilation_px,
                region_types=self._mask_cleanup_region_types,
            )

        return DetectionResult(
            regions=enriched_regions,
            mask=mask,
            metadata=result.metadata,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def run_stage(
        self,
        page_id: str,
        stage: PipelineStage,
        progress: StageProgressCallback | None = None,
    ) -> Any:
        session = self._sessions.get(page_id)
        self._check_dependencies(session, stage)

        def provider_progress(frac: float, msg: str) -> None:
            if progress:
                progress(stage, frac, msg)

        provider = await self._registry.get_or_load(stage, provider_progress)
        semaphore = self._semaphores[provider.resource_type]

        if self._event_bus is not None:
            await self._event_bus.publish(
                "stage_started",
                {"stage": stage.value, "page_id": page_id},
            )

        # run_id is shared across a run_all invocation when one is in flight,
        # otherwise each run_stage call gets its own.
        run_id = self._active_run_ids.get(page_id) or new_run_id()
        recorder = PhaseRecorder()
        token = set_recorder(recorder)
        stage_start = time.perf_counter()

        # Standalone stage invocations are cancellable too. If run_all already
        # registered itself as the current task, don't clobber it — the outer
        # run_all is the cancellation target.
        owns_current_task = page_id not in self._active_runs
        if owns_current_task:
            self._active_runs[page_id] = asyncio.current_task()  # type: ignore[arg-type]

        # Build the stage_progress aggregator for any stage when event_bus is wired.
        agg: StageProgressAggregator | None = None
        if self._event_bus is not None:
            present = {provider.name}
            if stage == PipelineStage.DETECT:
                for aux in self._registry.get_auxiliaries(PipelineStage.DETECT):
                    present.add(aux.name)
            weights, message_fn = stage_progress_config(stage, provider.name)
            agg = StageProgressAggregator(
                stage=stage,
                page_id=page_id,
                run_id=run_id,
                weights=weights,
                message_fn=message_fn,
                event_bus=self._event_bus,
                present_providers=present,
            )
        primary_progress = agg.make_provider_callback(provider.name) if agg else None

        async with AsyncExitStack() as agg_stack:
            if agg is not None:
                await agg_stack.enter_async_context(agg)
            try:
                page_short = page_id[:8]
                res_type = provider.resource_type.value
                if semaphore.locked():
                    log.info("  %s  %s  waiting for %s semaphore", page_short, stage.value.upper(), res_type)
                wait_start = time.perf_counter()
                async with semaphore:
                    sema_wait_ms = (time.perf_counter() - wait_start) * 1000.0
                    if sema_wait_ms > 10:
                        log.info("  %s  %s  acquired %s after %.0f ms", page_short, stage.value.upper(), res_type, sema_wait_ms)
                    hold_start = time.perf_counter()
                    result = await self._dispatch(
                        stage, session, primary_progress=primary_progress,
                    )
                    sema_hold_ms = (time.perf_counter() - hold_start) * 1000.0

                # Auxiliary fan-out runs OUTSIDE the primary semaphore so providers sharing
                # the same resource type (e.g., GPU primary + GPU segmenter) don't deadlock.
                aux_fan_out_ms = 0.0
                if stage == PipelineStage.DETECT:
                    auxiliaries = self._registry.get_auxiliaries(PipelineStage.DETECT)
                    if auxiliaries:
                        # Auxiliary calls install their own recorder; clear ours during
                        # the fan-out so the primary's phases aren't polluted. The token
                        # is consumed here — set it to None so cleanup below skips its
                        # reset if cancellation interrupts the fan-out before we
                        # reinstall the recorder.
                        reset_recorder(token)
                        token = None
                        aux_start = time.perf_counter()
                        result = await self._run_detect_auxiliaries(
                            result, session.image, auxiliaries, page_id,
                            aggregator=agg,
                        )
                        aux_fan_out_ms = (time.perf_counter() - aux_start) * 1000.0
                        token = set_recorder(recorder)

                if stage == PipelineStage.DETECT:
                    result = result.model_copy(update={"regions": sort_for_reading(result.regions)})

                persist_start = time.perf_counter()
                await self._sessions.persist_stage(page_id, stage, result)
                persist_ms = (time.perf_counter() - persist_start) * 1000.0
            except asyncio.CancelledError:
                # Only emit the SSE for standalone stage cancels — run_all has its
                # own handler that will emit one event for the whole run. Publish on
                # the "run_cancelled" channel so EventBus tags type=run_cancelled
                # (the bus overwrites event["type"] with the channel name).
                if owns_current_task and self._event_bus is not None:
                    await self._event_bus.publish(
                        "run_cancelled",
                        {
                            "page_id": page_id,
                            "run_id": run_id,
                            "executed": [],
                        },
                    )
                raise
            except Exception as exc:
                if self._event_bus is not None:
                    await self._event_bus.publish(
                        "stage_error",
                        {
                            "stage": stage.value,
                            "page_id": page_id,
                            "error": f"{type(exc).__name__}: {exc}",
                        },
                    )
                raise
            finally:
                if token is not None:
                    reset_recorder(token)
                if owns_current_task:
                    self._active_runs.pop(page_id, None)

        if self._event_bus is not None:
            await self._event_bus.publish(
                "stage_completed",
                {
                    "stage": stage.value,
                    "page_id": page_id,
                },
            )

        stage_total_ms = (time.perf_counter() - stage_start) * 1000.0

        log.info(
            "stage.complete",
            extra={
                "event_type": "stage.complete",
                "stage": stage.value,
                "page_id": page_id,
                "duration_ms": stage_total_ms,
                "detail": _stage_detail(stage, result),
            },
        )
        log.info(
            "perf.stage",
            extra={
                "event_type": "perf.stage",
                "run_id": run_id,
                "page_id": page_id,
                "stage": stage.value,
                "provider": provider.name,
                "role": "primary",
                "sema_wait_ms": sema_wait_ms,
                "sema_hold_ms": sema_hold_ms,
                "aux_fan_out_ms": aux_fan_out_ms,
                "persist_ms": persist_ms,
                "stage_total_ms": stage_total_ms,
                "phases": dict(recorder.phases),
                "gpu": {
                    "peak_alloc_mb": recorder.gpu_peak_alloc_mb,
                    "peak_reserved_mb": recorder.gpu_peak_reserved_mb,
                },
                "extras": dict(recorder.extras),
            },
        )
        return result

    async def run_all(
        self,
        page_id: str,
        progress: StageProgressCallback | None = None,
        started_event: asyncio.Event | None = None,
    ) -> None:
        session = self._sessions.get(page_id)
        run_id = new_run_id()
        self._active_run_ids[page_id] = run_id
        self._active_runs[page_id] = asyncio.current_task()  # type: ignore[arg-type]
        start_ts = time.time()
        start = time.perf_counter()
        pending = [s.value for s in STAGE_ORDER if s not in session.artifacts]
        skipped = [s.value for s in STAGE_ORDER if s in session.artifacts]
        page_short = page_id[:8]
        log.info("run_all  %s  pending=%s  skipped=%s", page_short, pending, skipped)
        executed: list[str] = []
        try:
            first = True
            for stage in STAGE_ORDER:
                if stage in session.artifacts:
                    continue
                await self.run_stage(page_id, stage, progress)
                executed.append(stage.value)
                if first and started_event is not None:
                    started_event.set()
                    first = False
            if started_event is not None and not started_event.is_set():
                started_event.set()
        except asyncio.CancelledError:
            log.info("run_all  %s  CANCELLED after %s", page_short, executed)
            if self._event_bus is not None:
                await self._event_bus.publish(
                    "run_cancelled",
                    {
                        "page_id": page_id,
                        "run_id": run_id,
                        "executed": executed,
                    },
                )
            raise
        finally:
            self._active_run_ids.pop(page_id, None)
            self._active_runs.pop(page_id, None)

        duration_ms = (time.perf_counter() - start) * 1000.0
        end_ts = time.time()
        log.info(
            "page.complete",
            extra={
                "event_type": "page.complete",
                "page_id": page_id,
                "duration_ms": duration_ms,
            },
        )
        log.info(
            "perf.run",
            extra={
                "event_type": "perf.run",
                "run_id": run_id,
                "page_id": page_id,
                "start_ts": start_ts,
                "end_ts": end_ts,
                "total_ms": duration_ms,
                "stages": executed,
            },
        )

    def cancel_current_run(self, page_id: str) -> bool:
        """Cancel the run_all in flight for *page_id*. Idempotent."""
        task = self._active_runs.get(page_id)
        if task is None or task.done():
            return False
        task.cancel()
        return True

    async def run_batch(
        self, page_ids: list[str],
    ) -> dict[str, dict[str, Any]]:
        """Run all stages for multiple pages concurrently with staggered launches."""
        results: dict[str, dict[str, Any]] = {}
        self._batch_task = asyncio.current_task()
        batch_start = time.perf_counter()
        log.info("batch    START  %d pages", len(page_ids))

        async def _run_one(pid: str, started: asyncio.Event | None) -> None:
            try:
                await self.run_all(pid, started_event=started)
                session = self._sessions.get(pid)
                results[pid] = {
                    "completed_stages": [s.value for s in session.completed_stages],
                }
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                results[pid] = {"error": f"{type(exc).__name__}: {exc}"}
                log.warning("batch    page %s failed: %s", pid[:8], exc)
                if started is not None and not started.is_set():
                    started.set()

        try:
            tasks: list[asyncio.Task[None]] = []
            prev_event: asyncio.Event | None = None
            for pid in page_ids:
                if prev_event is not None:
                    await prev_event.wait()
                started = asyncio.Event()
                tasks.append(asyncio.create_task(_run_one(pid, started)))
                prev_event = started
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            log.info("batch    CANCELLED after %.1f s", time.perf_counter() - batch_start)
            for t in tasks:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        finally:
            self._batch_task = None

        done = sum(1 for r in results.values() if "error" not in r)
        failed = sum(1 for r in results.values() if "error" in r)
        log.info("batch    DONE   %d ok, %d failed, %.1f s",
                 done, failed, time.perf_counter() - batch_start)
        return results

    def cancel_batch(self) -> bool:
        """Cancel the entire batch run. Idempotent."""
        task = self._batch_task
        if task is None or task.done():
            return False
        task.cancel()
        return True


def _attach_font_hints(
    regions: list[TextRegion],
    hints: list[FontHints],
) -> list[TextRegion]:
    if len(hints) != len(regions):
        return list(regions)
    return [
        region.model_copy(update={"font_hints": hint})
        for region, hint in zip(regions, hints)
    ]


def _clean_segmenter_mask(
    mask: np.ndarray,
    regions: list[TextRegion],
    dilation_px: int,
    region_types: Sequence[str],
) -> np.ndarray:
    """Zero every mask pixel that falls outside any matching region's bbox.

    ``region_types`` are matched case-insensitively against ``RegionType``
    values. ``dilation_px`` extends each bbox outward in all directions, so
    text the detector slightly mis-framed still survives the intersection.

    Precondition: ``mask`` must be a 2-D uint8 ndarray (not None).
    """
    types = {t.lower() for t in region_types}
    h, w = mask.shape
    union = np.zeros((h, w), dtype=bool)
    for region in regions:
        if region.region_type.value.lower() not in types:
            continue
        x0, y0, x1, y1 = region.bounding_box
        bx0 = max(0, int(x0) - dilation_px)
        by0 = max(0, int(y0) - dilation_px)
        bx1 = min(w, int(x1) + dilation_px)
        by1 = min(h, int(y1) + dilation_px)
        union[by0:by1, bx0:bx1] = True

    return np.where(union, mask, np.uint8(0))


def _stage_detail(stage: PipelineStage, result: Any) -> str:
    """Format the trailing detail column for a stage.complete log line."""
    if stage == PipelineStage.DETECT and hasattr(result, "regions"):
        return f"{len(result.regions)} regions"
    if stage == PipelineStage.OCR and isinstance(result, list):
        return f"{len(result)} texts"
    if stage == PipelineStage.TRANSLATE and isinstance(result, list):
        return f"{len(result)} texts"
    return ""
