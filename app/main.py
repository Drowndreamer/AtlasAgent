"""FastAPI entry point for Atlas Agent."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse

from app.config import Settings
from app.models.schemas import (
    CreateSessionRequest,
    HealthResponse,
    MessageRequest,
    RunResponse,
    SessionResponse,
)
from app.runtime import RuntimeService


def create_app(settings: Settings | None = None, gateway: Any | None = None) -> FastAPI:
    resolved_settings = settings or Settings.from_env(root=Path.cwd())
    runtime = RuntimeService(resolved_settings, gateway=gateway)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await runtime.initialize()
        yield
        await runtime.shutdown()

    app = FastAPI(title=resolved_settings.app_name, version="0.1.0", lifespan=lifespan)
    app.state.runtime = runtime

    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", app=resolved_settings.app_name, environment=resolved_settings.environment)

    @app.post("/api/sessions", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
    async def create_session(payload: CreateSessionRequest) -> dict[str, Any]:
        return await runtime.create_session(payload.title)

    @app.get("/api/sessions", response_model=list[SessionResponse])
    async def list_sessions(limit: int = Query(default=100, ge=1, le=500)) -> list[dict[str, Any]]:
        await runtime.initialize()
        return await runtime.repository.list_sessions(limit)

    @app.get("/api/sessions/{session_id}", response_model=SessionResponse)
    async def get_session(session_id: str) -> dict[str, Any]:
        await runtime.initialize()
        session = await runtime.repository.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="session not found")
        return session

    @app.delete("/api/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_session(session_id: str) -> Response:
        await runtime.initialize()
        if not await runtime.repository.delete_session(session_id):
            raise HTTPException(status_code=404, detail="session not found")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.post("/api/sessions/{session_id}/messages")
    async def send_message(
        session_id: str,
        payload: MessageRequest,
        request: Request,
        accept: str | None = Header(default=None),
    ) -> Any:
        try:
            accepted = await runtime.start_run(session_id, payload.message, payload.execution_mode)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="session not found") from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if payload.stream or (accept and "text/event-stream" in accept):
            return StreamingResponse(runtime.sse_body(accepted.run_id), media_type="text/event-stream")
        return accepted

    @app.get("/api/sessions/{session_id}/messages")
    async def list_messages(session_id: str) -> list[dict[str, Any]]:
        await runtime.initialize()
        if await runtime.repository.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        return await runtime.repository.list_messages(session_id)

    @app.get("/api/sessions/{session_id}/state")
    async def get_state(session_id: str) -> dict[str, Any]:
        await runtime.initialize()
        if await runtime.repository.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        checkpoint = await runtime.repository.get_checkpoint(session_id)
        latest_run = await runtime.repository.get_latest_run(session_id)
        return {"session_id": session_id, "thread_id": session_id, "checkpoint": checkpoint, "latest_run": latest_run}

    @app.get("/api/runs/{run_id}", response_model=RunResponse)
    async def get_run(run_id: str) -> dict[str, Any]:
        await runtime.initialize()
        run = await runtime.repository.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="run not found")
        return run

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel_run(run_id: str) -> dict[str, Any]:
        await runtime.initialize()
        if not await runtime.cancel_run(run_id):
            raise HTTPException(status_code=404, detail="run not found")
        return {"run_id": run_id, "status": "cancellation_requested"}

    @app.get("/api/runs/{run_id}/events")
    async def run_events(
        run_id: str,
        request: Request,
        after: int = Query(default=0, ge=0),
        stream: bool = Query(default=False),
        accept: str | None = Header(default=None),
    ) -> Any:
        await runtime.initialize()
        if await runtime.repository.get_run(run_id) is None:
            raise HTTPException(status_code=404, detail="run not found")
        if stream or (accept and "text/event-stream" in accept):
            return StreamingResponse(runtime.sse_body(run_id, after), media_type="text/event-stream")
        return await runtime.repository.list_events(run_id, after)

    @app.get("/api/sessions/{session_id}/trace")
    async def session_trace(session_id: str) -> dict[str, Any]:
        await runtime.initialize()
        if await runtime.repository.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        runs = await runtime.repository.list_runs(session_id, limit=200)
        traces = []
        for run in reversed(runs):
            traces.extend(await runtime.repository.list_events(run["id"]))
        traces.sort(key=lambda item: item.get("created_at", ""))
        return {"session_id": session_id, "runs": runs, "events": traces}

    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)


if __name__ == "__main__":
    run()
