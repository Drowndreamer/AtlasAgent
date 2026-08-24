"""The single bounded Agent Loop used by both API and tests."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Awaitable, Callable
from typing import Any

from app.agent.context import ContextManager
from app.agent.evaluator import Evaluator
from app.agent.gateway import (
    DecisionValidationError,
    GatewayError,
    ModelGateway,
    parse_decision,
)
from app.agent.loop_detector import LoopDetector
from app.agent.planner import Planner
from app.agent.recovery import RecoveryManager
from app.config import Settings
from app.models.schemas import AgentState, Decision, FinalDecision, ToolDecision
from app.safety.policy import SafetyPolicy, SafetyViolation
from app.storage.repository import Repository, utc_now
from app.tools.registry import ToolRegistry

EventCallback = Callable[[dict[str, Any]], Awaitable[None]]


class AgentLoop:
    def __init__(
        self,
        repository: Repository,
        gateway: ModelGateway,
        registry: ToolRegistry,
        policy: SafetyPolicy,
        context_manager: ContextManager,
        settings: Settings,
        *,
        planner: Planner | None = None,
        evaluator: Evaluator | None = None,
        recovery: RecoveryManager | None = None,
    ):
        self.repository = repository
        self.gateway = gateway
        self.registry = registry
        self.policy = policy
        self.context_manager = context_manager
        self.settings = settings
        self.planner = planner or Planner()
        self.evaluator = evaluator or Evaluator()
        self.recovery = recovery or RecoveryManager()

    async def run(
        self,
        session_id: str,
        user_input: str,
        execution_mode: str,
        run_id: str,
        *,
        cancel_event: asyncio.Event | None = None,
        on_event: EventCallback | None = None,
    ) -> AgentState:
        session = await self.repository.get_session(session_id)
        if session is None:
            raise ValueError(f"Session not found: {session_id}")
        turn_index = await self._next_turn(session_id)
        await self.repository.add_message(session_id, "user", user_input, turn_index=turn_index)
        state = await self._load_state(session_id, execution_mode)
        state.execution_mode = execution_mode  # type: ignore[assignment]
        state.done = False
        state.stop_reason = None
        state.last_answer = None
        state.reflection = None
        trace_id = run_id
        started = time.monotonic()
        detector = LoopDetector(self.settings.max_same_action)
        tool_call_count = len(state.tool_history)
        observations: list[str] = []
        provider_reasoning_content: str | None = None
        decision: Decision
        await self._emit(
            run_id,
            "run_started",
            {"run_id": run_id, "trace_id": trace_id, "execution_mode": execution_mode},
            on_event,
        )

        if execution_mode == "plan_and_execute" and not state.plan:
            state.plan = self.planner.plan(user_input)
            await self._emit(
                run_id,
                "plan_created",
                {"plan": [item.model_dump() for item in state.plan]},
                on_event,
            )

        try:
            for iteration in range(self.settings.max_iterations):
                state.iteration = iteration + 1
                if await self._should_stop(started, cancel_event):
                    decision = self.recovery.final_for_limit(
                        reason="cancelled" if cancel_event and cancel_event.is_set() else "runtime_timeout",
                        completed=self._completed_steps(state),
                        pending=self._pending_steps(state),
                    )
                    return await self._complete(
                        session_id, run_id, state, decision, "cancelled" if cancel_event and cancel_event.is_set() else "runtime_timeout", on_event
                    )
                await self.repository.update_run(run_id, iteration_count=state.iteration)
                await self.repository.save_checkpoint(session_id, state.model_dump(mode="json"))

                plan = [item.model_dump() for item in state.plan] if state.plan else None
                context = await self.context_manager.build_context(
                    session_id,
                    plan=plan,
                    provider_reasoning_content=provider_reasoning_content,
                )
                if context.usage_ratio > 0.8:
                    compacted = await self.context_manager.compact(session_id)
                    await self._emit(
                        run_id,
                        "context_compacted",
                        {
                            "before_tokens": context.token_usage,
                            "after_tokens": compacted.token_usage,
                            "limit": compacted.token_limit,
                            "usage_ratio": compacted.usage_ratio,
                            "compacted_messages": compacted.metadata.get("compacted_messages", 0),
                        },
                        on_event,
                    )
                    context = compacted

                await self._emit(
                    run_id,
                    "model_started",
                    {
                        "iteration": state.iteration,
                        "node": "planner" if execution_mode == "plan_and_execute" and iteration == 0 else "react_agent",
                        "context_usage": context.usage_ratio,
                    },
                    on_event,
                )
                try:
                    response = await self.gateway.complete(
                        context.messages,
                        [spec.as_schema() for spec in self.registry.list()],
                    )
                    state.token_usage["prompt"] = state.token_usage.get("prompt", 0) + response.prompt_tokens
                    state.token_usage["completion"] = state.token_usage.get("completion", 0) + response.completion_tokens
                    await self.repository.update_run(
                        run_id,
                        prompt_tokens=state.token_usage["prompt"],
                        completion_tokens=state.token_usage["completion"],
                    )
                    await self._emit(
                        run_id,
                        "model_completed",
                        {
                            "iteration": state.iteration,
                            "provider": response.provider,
                            "model": response.model,
                            "prompt_tokens": response.prompt_tokens,
                            "completion_tokens": response.completion_tokens,
                            "latency_ms": response.latency_ms,
                            "finish_reason": response.finish_reason,
                            "context_usage": context.usage_ratio,
                        },
                        on_event,
                    )
                    decision = parse_decision(response.content)
                except (GatewayError, DecisionValidationError) as exc:
                    await self._emit(
                        run_id,
                        "reflection_created",
                        {"failure": str(exc), "cause": "model_output_or_transport_error"},
                        on_event,
                    )
                    state.reflection = await self.gateway.reflect(str(exc), state.model_dump(mode="json"))
                    decision = self.recovery.final_for_model_error(str(exc), observations)
                    return await self._complete(
                        session_id,
                        run_id,
                        state,
                        decision,
                        "model_error",
                        on_event,
                        error_message=str(exc),
                    )

                if isinstance(decision, FinalDecision):
                    if state.plan and state.current_step < len(state.plan):
                        state.plan[state.current_step].status = "completed"
                        state.plan[state.current_step].result = decision.answer[:2000]
                    return await self._complete(session_id, run_id, state, decision, "natural", on_event)

                if not isinstance(decision, ToolDecision):
                    return await self._complete(
                        session_id,
                        run_id,
                        state,
                        self.recovery.final_for_limit(reason="invalid_decision", completed=[], pending=[]),
                        "invalid_decision",
                        on_event,
                    )
                try:
                    self.policy.validate_calls(decision.tool_calls)
                except SafetyViolation as exc:
                    state.reflection = await self.gateway.reflect(str(exc), state.model_dump(mode="json"))
                    await self._emit(
                        run_id,
                        "reflection_created",
                        state.reflection.model_dump(),
                        on_event,
                    )
                    final = self.recovery.final_for_safety_error(str(exc), observations)
                    return await self._complete(
                        session_id,
                        run_id,
                        state,
                        final,
                        "safety_violation",
                        on_event,
                        error_message=str(exc),
                    )

                if tool_call_count + len(decision.tool_calls) > self.settings.max_tool_calls:
                    final = self.recovery.final_for_limit(
                        reason="max_tool_calls",
                        completed=self._completed_steps(state),
                        pending=self._pending_steps(state),
                    )
                    return await self._complete(session_id, run_id, state, final, "max_tool_calls", on_event)

                await self.repository.add_message(
                    session_id,
                    "assistant",
                    decision.summary or "模型请求调用工具",
                    turn_index=turn_index,
                    metadata={
                        "decision_type": "tool_call",
                        "reasoning_continuation_required": bool(response.reasoning_content),
                        "tool_calls": [call.model_dump(mode="json") for call in decision.tool_calls],
                    },
                )
                # Keep DeepSeek's thinking continuation only for the next in-memory iteration.
                provider_reasoning_content = response.reasoning_content
                hashes = [self.registry.action_hash(call) for call in decision.tool_calls]
                tool_call_count += len(decision.tool_calls)
                for call in decision.tool_calls:
                    await self._emit(
                        run_id,
                        "tool_started",
                        {"iteration": state.iteration, "tool_name": call.name, "arguments": call.arguments},
                        on_event,
                    )
                results = await self.registry.execute_batch(decision.tool_calls)
                for call, result, action_hash in zip(decision.tool_calls, results, hashes, strict=True):
                    observation = result.content or result.summary
                    observations.append(observation)
                    state.tool_history.append(
                        {
                            "iteration": state.iteration,
                            "tool_name": call.name,
                            "arguments": call.arguments,
                            "action_hash": action_hash,
                            "success": result.success,
                            "summary": result.summary,
                        }
                    )
                    await self.repository.add_message(
                        session_id,
                        "tool",
                        observation,
                        turn_index=turn_index,
                        tool_name=call.name,
                        tool_call_id=call.call_id,
                        metadata={"summary": result.summary, "success": result.success, **result.metadata},
                    )
                    await self._emit(
                        run_id,
                        "tool_completed" if result.success else "tool_failed",
                        {
                            "iteration": state.iteration,
                            "tool_name": call.name,
                            "success": result.success,
                            "summary": result.summary,
                            "truncated": result.truncated,
                            "retryable": result.retryable,
                        },
                        on_event,
                    )
                fingerprint = hashlib.sha1("|".join(observations[-len(results) :]).encode()).hexdigest()[:16]
                detector.record(decision.tool_calls, hashes, fingerprint)
                if detector.is_stuck():
                    reason = detector.reason()
                    await self._emit(run_id, "loop_detected", {"reason": reason}, on_event)
                    state.reflection = await self.gateway.reflect(reason, state.model_dump(mode="json"))
                    await self._emit(run_id, "reflection_created", state.reflection.model_dump(), on_event)
                    final = self.recovery.final_after_loop(state.reflection, observations)
                    return await self._complete(session_id, run_id, state, final, "loop_detected", on_event)
                if state.plan and state.current_step < len(state.plan):
                    step = state.plan[state.current_step]
                    step.status = "completed" if all(result.success for result in results) else "failed"
                    step.result = "\n".join(observations[-len(results) :])[:2000]
                    state.current_step += 1
                await self.repository.save_checkpoint(session_id, state.model_dump(mode="json"))
            final = self.recovery.final_for_limit(
                reason="max_iterations",
                completed=self._completed_steps(state),
                pending=self._pending_steps(state),
            )
            return await self._complete(session_id, run_id, state, final, "max_iterations", on_event)
        except asyncio.CancelledError:
            final = self.recovery.final_for_limit(
                reason="cancelled", completed=self._completed_steps(state), pending=self._pending_steps(state)
            )
            return await self._complete(session_id, run_id, state, final, "cancelled", on_event)
        except Exception as exc:
            state.stop_reason = "error"
            await self.repository.update_run(run_id, status="failed", error_message=str(exc), finished_at=utc_now())
            await self._emit(run_id, "run_completed", {"status": "failed", "error": str(exc)}, on_event)
            raise

    async def _complete(
        self,
        session_id: str,
        run_id: str,
        state: AgentState,
        decision: FinalDecision,
        stop_reason: str,
        on_event: EventCallback | None,
        error_message: str | None = None,
    ) -> AgentState:
        state.done = True
        state.stop_reason = stop_reason
        state.last_answer = decision.answer
        messages = await self.repository.list_messages(session_id)
        turn_index = max((int(item["turn_index"]) for item in messages), default=0)
        await self.repository.add_message(session_id, "assistant", decision.answer, turn_index=turn_index)
        await self.repository.save_checkpoint(session_id, state.model_dump(mode="json"))
        status = (
            "cancelled"
            if stop_reason == "cancelled"
            else "failed"
            if stop_reason in {"model_error", "safety_violation", "invalid_decision"}
            else "completed"
        )
        await self.repository.update_run(
            run_id,
            status=status,
            stop_reason=stop_reason,
            iteration_count=state.iteration,
            prompt_tokens=state.token_usage.get("prompt", 0),
            completion_tokens=state.token_usage.get("completion", 0),
            error_message=error_message,
            finished_at=utc_now(),
        )
        # Emit small answer chunks with a short yield between them. Without the
        # pause, the async task can append every event before the SSE producer
        # gets a chance to observe the first one, which looks like one large
        # response in browsers even though the payload contains many deltas.
        chunks = self._answer_chunks(decision.answer)
        for index, chunk in enumerate(chunks):
            await self._emit(run_id, "assistant_delta", {"content": chunk}, on_event)
            if index < len(chunks) - 1:
                await asyncio.sleep(0.035)
        await self._emit(
            run_id,
            "run_completed",
            {
                "status": status,
                "stop_reason": stop_reason,
                "answer": decision.answer,
                **({"error_message": error_message} if error_message else {}),
            },
            on_event,
        )
        return state

    @staticmethod
    def _answer_chunks(answer: str, target_size: int = 18) -> list[str]:
        """Split a final answer into bounded unicode-safe SSE deltas."""

        if len(answer) <= 1:
            return [answer]
        size = max(1, min(target_size, max(1, len(answer) // 3)))
        return [answer[index : index + size] for index in range(0, len(answer), size)]

    async def _emit(
        self,
        run_id: str,
        event_type: str,
        payload: dict[str, Any],
        on_event: EventCallback | None,
    ) -> None:
        event = await self.repository.append_event(run_id, event_type, payload)
        if on_event:
            await on_event(event)

    async def _next_turn(self, session_id: str) -> int:
        messages = await self.repository.list_messages(session_id)
        return max((int(item["turn_index"]) for item in messages), default=-1) + 1

    async def _load_state(self, session_id: str, execution_mode: str) -> AgentState:
        checkpoint = await self.repository.get_checkpoint(session_id)
        if checkpoint and checkpoint.get("state") and not checkpoint["state"].get("done"):
            try:
                return AgentState.model_validate(checkpoint["state"])
            except Exception:
                pass
        return AgentState(execution_mode=execution_mode)  # type: ignore[arg-type]

    async def _should_stop(self, started: float, cancel_event: asyncio.Event | None) -> bool:
        return bool(cancel_event and cancel_event.is_set()) or time.monotonic() - started >= self.settings.max_runtime_seconds

    @staticmethod
    def _completed_steps(state: AgentState) -> list[str]:
        return [item.description for item in state.plan if item.status == "completed"]

    @staticmethod
    def _pending_steps(state: AgentState) -> list[str]:
        return [item.description for item in state.plan if item.status != "completed"]
