"""Pre-execution allow-list and risk policy."""

from __future__ import annotations

from app.models.schemas import ToolCall
from app.tools.registry import ToolRegistry


class SafetyViolation(Exception):
    pass


class SafetyPolicy:
    def __init__(self, registry: ToolRegistry):
        self.registry = registry

    def validate_calls(self, calls: list[ToolCall]) -> None:
        if len(calls) > 10:
            raise SafetyViolation("单轮工具调用数量超过上限")
        for call in calls:
            spec = self.registry.get(call.name)
            if spec is None:
                raise SafetyViolation(f"工具不在白名单中: {call.name}")
            if spec.risk_level == "high":
                raise SafetyViolation(f"高风险工具默认拒绝: {call.name}")
            try:
                spec.input_model.model_validate(call.arguments)
            except Exception as exc:
                raise SafetyViolation(f"工具 {call.name} 参数不符合 Schema") from exc
