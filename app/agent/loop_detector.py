"""Deterministic detection of repeated and ping-pong actions."""

from __future__ import annotations

from collections import deque

from app.models.schemas import ToolCall


class LoopDetector:
    def __init__(self, max_same_action: int = 3):
        self.max_same_action = max_same_action
        self.action_hashes: deque[str] = deque(maxlen=20)
        self.tool_names: deque[str] = deque(maxlen=8)
        self.observation_hashes: deque[str] = deque(maxlen=8)

    def record(self, calls: list[ToolCall], action_hashes: list[str], observation_fingerprint: str = "") -> None:
        self.action_hashes.extend(action_hashes)
        self.tool_names.extend(call.name for call in calls)
        if observation_fingerprint:
            self.observation_hashes.append(observation_fingerprint)

    def repeated_action(self) -> bool:
        if not self.action_hashes:
            return False
        last = self.action_hashes[-1]
        count = 0
        for value in reversed(self.action_hashes):
            if value != last:
                break
            count += 1
        return count >= self.max_same_action

    def ping_pong(self) -> bool:
        if len(self.tool_names) < 4:
            return False
        values = list(self.tool_names)[-4:]
        return values[0] == values[2] and values[1] == values[3] and values[0] != values[1]

    def no_progress(self) -> bool:
        if len(self.observation_hashes) < 3:
            return False
        return len(set(list(self.observation_hashes)[-3:])) == 1

    def is_stuck(self) -> bool:
        return self.repeated_action() or self.ping_pong() or self.no_progress()

    def reason(self) -> str:
        if self.repeated_action():
            return "same_action_repeated"
        if self.ping_pong():
            return "ping_pong_actions"
        if self.no_progress():
            return "no_progress"
        return "unknown"
