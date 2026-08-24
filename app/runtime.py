"""Application service wiring persistence, tools, gateway and AgentLoop."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from typing import Any

from app.agent.context import ContextManager
from app.agent.gateway import ModelGateway, build_gateway
from app.agent.loop import AgentLoop
from app.config import Settings
from app.models.schemas import ExecutionMode, RunAccepted
from app.safety.policy import SafetyPolicy
from app.storage.database import Database
from app.storage.repository import Repository
from app.tools.builtin import build_builtin_tools
from app.tools.registry import ToolRegistry


class RuntimeService:
    def __init__(self, settings: Settings, gateway: ModelGateway | None = None):
        self.settings = settings
        self.database = Database(settings.database_path)
        self.repository = Repository(self.database)
        self.gateway = gateway or build_gateway(settings)
        self.registry = ToolRegistry(settings)
        for spec in build_builtin_tools(settings):
            self.registry.register(spec)
        self.policy = SafetyPolicy(self.registry)
        self.context_manager = ContextManager(self.repository, self.gateway, settings)
        self.loop = AgentLoop(
            self.repository,
            self.gateway,
            self.registry,
            self.policy,
            self.context_manager,
            settings,
        )
        self.tasks: dict[str, asyncio.Task[Any]] = {}
        self.cancel_events: dict[str, asyncio.Event] = {}
        self._initialized = False
        self._init_lock = asyncio.Lock()

    async def initialize(self) -> None:
        if self._initialized:
            return
        async with self._init_lock:
            if not self._initialized:
                self.settings.ensure_directories()
                await self.database.initialize()
                self._initialized = True

    async def shutdown(self) -> None:
        for event in self.cancel_events.values():
            event.set()
        tasks = list(self.tasks.values())
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.tasks.clear()
        self.cancel_events.clear()

    async def create_session(self, title: str) -> dict[str, Any]:
        await self.initialize()
        return await self.repository.create_session(title)

    async def start_run(self, session_id: str, message: str, execution_mode: ExecutionMode) -> RunAccepted:
        await self.initialize()
        if await self.repository.get_session(session_id) is None:
            raise KeyError(session_id)
        active = await self.repository.get_latest_run(session_id)
        if active and active["status"] == "running":
            raise RuntimeError("该会话已有运行中的任务")
        run = await self.repository.create_run(session_id, execution_mode)
        cancel_event = asyncio.Event()
        task = asyncio.create_task(self._run_task(run["id"], session_id, message, execution_mode, cancel_event))
        self.tasks[run["id"]] = task
        self.cancel_events[run["id"]] = cancel_event
        return RunAccepted(
            run_id=run["id"], session_id=session_id, execution_mode=execution_mode, status="running"
        )

    async def _run_task(
        self,
        run_id: str,
        session_id: str,
        message: str,
        execution_mode: ExecutionMode,
        cancel_event: asyncio.Event,
    ) -> None:
        try:
            await self.loop.run(
                session_id,
                message,
                execution_mode,
                run_id,
                cancel_event=cancel_event,
            )
        except Exception as exc:
            # AgentLoop persists the failure; retain it in the task for diagnostics without crashing the server.
            with contextlib.suppress(Exception):
                await self.repository.update_run(
                    run_id, status="failed", error_message=str(exc), finished_at=__import__("datetime").datetime.now(__import__("datetime").UTC).isoformat()
                )
                # Keep SSE consumers from hanging or ending without a terminal
                # event when an unexpected exception escapes the loop.
                events = await self.repository.list_events(run_id)
                if not events or events[-1]["event_type"] != "run_completed":
                    await self.repository.append_event(
                        run_id,
                        "run_completed",
                        {"status": "failed", "stop_reason": "error", "error_message": str(exc)},
                    )
        finally:
            self.tasks.pop(run_id, None)
            self.cancel_events.pop(run_id, None)

    async def cancel_run(self, run_id: str) -> bool:
        await self.initialize()
        run = await self.repository.get_run(run_id)
        if not run:
            return False
        event = self.cancel_events.get(run_id)
        if event:
            event.set()
            return True
        if run["status"] == "running":
            await self.repository.update_run(run_id, status="cancelled", stop_reason="cancelled")
        return True

    async def wait_run(self, run_id: str, timeout: float = 30) -> dict[str, Any] | None:
        task = self.tasks.get(run_id)
        if task:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        return await self.repository.get_run(run_id)

    async def stream_events(self, run_id: str, after: int = 0) -> AsyncIterator[dict[str, Any]]:
        await self.initialize()
        cursor = after
        terminal_waits = 0
        while True:
            events = await self.repository.list_events(run_id, cursor)
            for event in events:
                cursor = event["sequence"]
                yield event
            if events:
                terminal_waits = 0
            run = await self.repository.get_run(run_id)
            if run is None:
                return
            if run["status"] != "running" and not events:
                # _complete updates the run row before appending the final
                # deltas. Wait until the terminal event is observable so an
                # SSE client never loses the final answer boundary.
                completed = await self.repository.list_events(run_id, cursor)
                if any(item["event_type"] == "run_completed" for item in completed):
                    return
                terminal_waits += 1
                if terminal_waits >= 100:
                    return
            await asyncio.sleep(0.05)

    async def sse_body(self, run_id: str, after: int = 0) -> AsyncIterator[str]:
        async for event in self.stream_events(run_id, after):
            yield f"id: {event['sequence']}\nevent: {event['event_type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
