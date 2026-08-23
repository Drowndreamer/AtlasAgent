"""Lightweight evaluator used after plan steps and tool observations."""

from __future__ import annotations

from typing import Any


class Evaluator:
    def evaluate_step(self, result: str, *, success: bool) -> dict[str, Any]:
        return {"passed": success and bool(result.strip()), "reason": "有结果" if success else "工具失败"}

    def evaluate_task(self, answer: str | None, state: dict[str, Any]) -> dict[str, Any]:
        return {"passed": bool(answer and answer.strip()), "reason": "存在最终回答" if answer else "缺少最终回答"}
