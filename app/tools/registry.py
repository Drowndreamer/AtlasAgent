"""Tool registry and bounded execution helpers."""

from __future__ import annotations

import asyncio
import builtins
import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.models.schemas import ToolCall, ToolResult

ToolFunction = Callable[[Any], Awaitable[ToolResult]]


@dataclass(slots=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    risk_level: str
    timeout_seconds: float
    retryable: bool
    idempotent: bool
    execute: ToolFunction

    def as_schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.input_model.model_json_schema(),
        }


class ToolExecutionError(Exception):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class ToolRegistry:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"Tool already registered: {spec.name}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def require(self, name: str) -> ToolSpec:
        spec = self.get(name)
        if spec is None:
            raise ToolExecutionError(f"Unknown tool: {name}")
        return spec

    def list(self) -> builtins.list[ToolSpec]:
        return [*self._tools.values()]

    def action_hash(self, call: ToolCall) -> str:
        payload = json.dumps(
            {"name": call.name, "arguments": call.arguments},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]

    async def execute(self, call: ToolCall) -> ToolResult:
        try:
            spec = self.require(call.name)
        except ToolExecutionError as exc:
            return ToolResult(
                success=False,
                summary="工具不在白名单中",
                content=str(exc),
                retryable=False,
                metadata={"error_type": "unknown_tool"},
            )
        try:
            arguments = spec.input_model.model_validate(call.arguments)
        except ValidationError as exc:
            return ToolResult(
                success=False,
                summary="工具参数校验失败",
                content=str(exc),
                retryable=False,
                metadata={"error_type": "validation_error"},
            )

        attempts = 1 + (self.settings.max_retries if spec.retryable else 0)
        last_error: ToolExecutionError | None = None
        for attempt in range(attempts):
            try:
                result = await asyncio.wait_for(spec.execute(arguments), timeout=spec.timeout_seconds)
                if result.success or not result.retryable or attempt + 1 >= attempts:
                    return self._bound_result(result)
            except TimeoutError:
                last_error = ToolExecutionError(
                    f"工具 {spec.name} 执行超时 ({spec.timeout_seconds:g}s)", retryable=spec.retryable
                )
            except ToolExecutionError as exc:
                last_error = exc
            except Exception as exc:  # tool failures are data, not graph crashes
                last_error = ToolExecutionError(str(exc) or exc.__class__.__name__, retryable=spec.retryable)
            if attempt + 1 < attempts:
                await asyncio.sleep(min(0.2 * (2**attempt), 1.5))
        error = last_error or ToolExecutionError("工具执行失败")
        return ToolResult(
            success=False,
            summary=f"工具 {spec.name} 执行失败",
            content=str(error),
            retryable=error.retryable,
            metadata={"error_type": error.__class__.__name__},
        )

    async def execute_batch(
        self, calls: builtins.list[ToolCall]
    ) -> builtins.list[ToolResult]:
        if not calls:
            return []
        semaphore = asyncio.Semaphore(max(1, self.settings.max_concurrent_tools))

        async def bounded(call: ToolCall) -> ToolResult:
            async with semaphore:
                return await self.execute(call)

        # Preserve input order even when independent read-only tools run concurrently.
        return await asyncio.gather(*(bounded(call) for call in calls))

    def _bound_result(self, result: ToolResult) -> ToolResult:
        max_chars = self.settings.max_tool_result_chars
        if len(result.content) <= max_chars:
            return result
        return result.model_copy(
            update={
                "content": result.content[:max_chars] + "\n[内容已截断]",
                "truncated": True,
            }
        )
