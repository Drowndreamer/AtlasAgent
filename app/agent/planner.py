"""Structured Plan-and-Execute planning primitives."""

from __future__ import annotations

import re

from app.models.schemas import PlanStep


class Planner:
    def plan(self, task: str) -> list[PlanStep]:
        parts = [part.strip() for part in re.split(r"(?:\n|然后|并且|以及|;|；)", task) if part.strip()]
        if len(parts) <= 1:
            parts = ["理解任务并确定所需信息", "执行必要的工具调用并核对结果", "整理结果并给出最终回答"]
        return [
            PlanStep(id=f"step-{index + 1}", description=part[:500], dependencies=[f"step-{index}"] if index else [])
            for index, part in enumerate(parts[:8])
        ]
