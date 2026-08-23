"""Shared Pydantic contracts for API requests and runtime decisions."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ExecutionMode = Literal["react", "plan_and_execute"]


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    arguments: dict[str, Any] = Field(default_factory=dict)
    call_id: str | None = Field(default=None, max_length=100)


class ToolDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["tool_call"]
    summary: str = Field(default="", max_length=1000)
    tool_calls: list[ToolCall] = Field(min_length=1, max_length=10)


class FinalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["final"]
    summary: str = Field(default="", max_length=1000)
    answer: str = Field(min_length=1)
    sources: list[str] = Field(default_factory=list, max_length=20)


Decision = ToolDecision | FinalDecision


class PlanStep(BaseModel):
    id: str = Field(min_length=1, max_length=50)
    description: str = Field(min_length=1, max_length=500)
    status: Literal["pending", "in_progress", "completed", "failed"] = "pending"
    dependencies: list[str] = Field(default_factory=list)
    result: str | None = None


class Reflection(BaseModel):
    failure: str
    cause: str
    lesson: str
    next_action: str


class ModelResponse(BaseModel):
    content: str
    tool_calls: list[ToolCall] = Field(default_factory=list)
    # Provider-only continuation for thinking models. It must never be persisted or displayed.
    reasoning_content: str | None = None
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    finish_reason: str = "stop"


class ToolResult(BaseModel):
    success: bool
    content: str = ""
    summary: str = ""
    truncated: bool = False
    retryable: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentState(BaseModel):
    """Serializable graph state; persisted as a checkpoint after each iteration."""

    model_config = ConfigDict(extra="forbid")

    messages: list[dict[str, Any]] = Field(default_factory=list)
    execution_mode: ExecutionMode = "react"
    plan: list[PlanStep] = Field(default_factory=list)
    current_step: int = 0
    tool_history: list[dict[str, Any]] = Field(default_factory=list)
    reflection: Reflection | None = None
    iteration: int = 0
    token_usage: dict[str, int] = Field(default_factory=lambda: {"prompt": 0, "completion": 0})
    done: bool = False
    stop_reason: str | None = None
    last_answer: str | None = None


class CreateSessionRequest(BaseModel):
    title: str = Field(default="新会话", min_length=1, max_length=200)


class MessageRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    execution_mode: ExecutionMode = "react"
    stream: bool = False

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("message cannot be blank")
        return value


class SessionResponse(BaseModel):
    id: str
    thread_id: str
    title: str
    status: str
    summary: str | None = None
    created_at: str
    updated_at: str
    token_estimate: int = 0


class MessageResponse(BaseModel):
    id: str
    session_id: str
    role: str
    content: str
    turn_index: int
    tool_name: str | None = None
    tool_call_id: str | None = None
    token_estimate: int = 0
    is_summary: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class RunAccepted(BaseModel):
    run_id: str
    session_id: str
    execution_mode: ExecutionMode
    status: str


class RunResponse(BaseModel):
    id: str
    session_id: str
    status: str
    execution_mode: ExecutionMode
    iteration_count: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    stop_reason: str | None = None
    error_message: str | None = None
    started_at: str
    finished_at: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok"]
    app: str
    environment: str
