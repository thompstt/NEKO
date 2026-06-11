from fastapi import Request
from neko.pipeline.session import SessionManager
from neko.pipeline.scheduler import PipelineScheduler
from neko.runtime.registry import ProviderRegistry
from neko.runtime.event_bus import EventBus


def get_sessions(request: Request) -> SessionManager:
    return request.app.state.sessions


def get_scheduler(request: Request) -> PipelineScheduler:
    return request.app.state.scheduler


def get_registry(request: Request) -> ProviderRegistry:
    return request.app.state.registry


def get_event_bus(request: Request) -> EventBus:
    return request.app.state.event_bus


def get_model_registry(request: Request):
    from neko.runtime.model_registry import ModelRegistry
    return request.app.state.model_registry


def get_library(request: Request):
    from neko.runtime.library_store import LibraryStore  # noqa: F401 (typing only)
    return request.app.state.library
