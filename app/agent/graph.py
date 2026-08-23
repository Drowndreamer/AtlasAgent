"""Graph facade.

The MVP keeps orchestration in :class:`AgentLoop` so it remains easy to test. This
facade is the stable seam for replacing the internal runner with a LangGraph
StateGraph without changing API or persistence contracts.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from app.agent.loop import AgentLoop
from app.models.schemas import AgentState, ExecutionMode


class AgentGraph:
    def __init__(self, loop: AgentLoop):
        self.loop = loop

    async def ainvoke(
        self,
        session_id: str,
        user_input: str,
        execution_mode: ExecutionMode,
        run_id: str,
        *,
        cancel_event: asyncio.Event | None = None,
        on_event: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> AgentState:
        return await self.loop.run(
            session_id,
            user_input,
            execution_mode,
            run_id,
            cancel_event=cancel_event,
            on_event=on_event,
        )


def build_graph(loop: AgentLoop) -> AgentGraph:
    return AgentGraph(loop)
