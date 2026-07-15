"""FastAPI application factory for the local developer demo."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from mem01session import close_shared_runtimes

from .demo import DemoStore, UnknownConversationError
from .memory import MemoryService
from .models import MessageRequest, SettingsUpdate
from .settings import SettingsService, sanitize_error

PACKAGE_ROOT = Path(__file__).parent


def _error(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message}}, status_code=status
    )


def create_app(
    *,
    settings: SettingsService | None = None,
    demo: DemoStore | None = None,
    memory: Any | None = None,
    project_root: Path | None = None,
) -> FastAPI:
    runtime_root = Path.cwd() if project_root is None else Path(project_root)
    settings = settings or SettingsService(runtime_root)
    shared_lock = demo.lock if demo else __import__("asyncio").Lock()
    memory = memory or MemoryService(runtime_root / "data")
    demo = demo or DemoStore(runtime_root / "data", memory, shared_lock)

    async def close_memory(method: str) -> None:
        operation = getattr(memory, method, None)
        if callable(operation):
            await operation()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        try:
            await close_memory("close")
        finally:
            await close_shared_runtimes()

    application = FastAPI(title="Mem01Session Demo", lifespan=lifespan)
    application.state.settings = settings
    application.state.demo = demo
    application.state.memory = memory
    application.mount(
        "/static", StaticFiles(directory=PACKAGE_ROOT / "static"), name="static"
    )
    templates = Jinja2Templates(directory=PACKAGE_ROOT / "templates")

    @application.exception_handler(RequestValidationError)
    async def request_validation_error(
        _request: Request, _validation_error: RequestValidationError
    ) -> JSONResponse:
        return _error("validation_error", "Request validation failed", status=422)

    @application.middleware("http")
    async def defensive_headers(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; script-src 'self'; "
            "img-src 'self' data:; connect-src 'self'"
        )
        return response

    @application.get("/")
    async def index(request: Request) -> Any:
        return templates.TemplateResponse(
            request=request, name="index.html", context={}
        )

    @application.get("/api/status")
    async def status(sync_memory: bool = False) -> dict[str, Any]:
        config = settings.status()
        state: dict[str, Any] | None = None
        warning: dict[str, str] | None = None
        if demo.manifest_path.exists():
            try:
                state = await demo.snapshot(
                    include_lifecycle=bool(config["ready"] and sync_memory)
                )
            except Exception:
                state = await demo.snapshot(include_lifecycle=False)
                warning = {
                    "code": "memory_runtime_unavailable",
                    "message": (
                        "Long-term memory is unavailable. Check Settings and retry."
                    ),
                }
        response: dict[str, Any] = {"configuration": config, "demo": state}
        if warning is not None:
            response["warning"] = warning
        return response

    @application.post("/api/settings")
    async def update_settings(payload: SettingsUpdate) -> Any:
        async with demo.lock:
            try:
                updated = settings.update(payload.values, remove=payload.remove)
                try:
                    await close_memory("reset")
                finally:
                    await close_shared_runtimes()
                return {"configuration": updated}
            except ValueError as error:
                return _error("validation_error", str(error), 422)

    @application.post("/api/demo/initialize")
    async def initialize() -> Any:
        if not settings.status()["ready"]:
            return _error(
                "configuration_missing",
                "Add the two required settings to run the demo.",
                409,
            )
        async with demo.lock:
            try:
                return await demo.initialize(locked=True)
            except Exception as error:
                return _error("memory_operation_failed", sanitize_error(error), 502)

    @application.post("/api/sessions")
    async def new_session() -> Any:
        if not settings.status()["ready"]:
            return _error(
                "configuration_missing",
                "Add the two required settings to run the demo.",
                409,
            )
        async with demo.lock:
            return await demo.new_session(locked=True)

    @application.delete("/api/sessions/{session_id}")
    async def delete_session(session_id: str) -> Any:
        async with demo.lock:
            try:
                return await demo.delete_session(session_id, locked=True)
            except UnknownConversationError:
                return _error(
                    "session_not_found", "That conversation does not exist.", 404
                )
            except Exception as error:
                return _error("memory_operation_failed", sanitize_error(error), 502)

    @application.delete("/api/demo/data")
    async def clear_all_data() -> Any:
        if not settings.status()["ready"]:
            return _error(
                "configuration_missing",
                "Add the two required settings to clear durable memory.",
                409,
            )
        async with demo.lock:
            try:
                return await demo.clear_all_data(locked=True)
            except Exception as error:
                return _error("memory_operation_failed", sanitize_error(error), 502)

    @application.post("/api/sessions/{session_id}/messages")
    async def message(session_id: str, payload: MessageRequest) -> Any:
        if not settings.status()["ready"]:
            return _error(
                "configuration_missing",
                "Add the two required settings to run the demo.",
                409,
            )
        async with demo.lock:
            try:
                observation = await demo.run_and_record_turn(
                    session_id, payload.message.strip(), locked=True
                )
                response = observation.model_dump()
                response["answer_latencies_ms"] = demo.answer_latencies(session_id)
                return response
            except UnknownConversationError:
                return _error(
                    "session_not_found", "That conversation does not exist.", 404
                )
            except Exception as error:
                return _error("memory_operation_failed", sanitize_error(error), 502)

    return application


app = create_app()
