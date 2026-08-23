"""Execution mode router for callers that want an optional auto recommendation."""

from __future__ import annotations

import re
from typing import Literal

ExecutionModeRecommendation = Literal["react", "plan_and_execute"]


class TaskRouter:
    def recommend(self, task: str) -> ExecutionModeRecommendation:
        complex_markers = ("compare", "research", "分析", "比较", "研究", "多步骤", "并且", "然后")
        if len(task) > 180 or any(re.search(marker, task, re.IGNORECASE) for marker in complex_markers):
            return "plan_and_execute"
        return "react"
