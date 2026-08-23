"""Bounded recovery and termination responses."""

from __future__ import annotations

from app.models.schemas import FinalDecision, Reflection


class RecoveryManager:
    def final_for_limit(self, *, reason: str, completed: list[str], pending: list[str]) -> FinalDecision:
        completed_text = "；".join(completed[-5:]) if completed else "暂无"
        pending_text = "；".join(pending[:5]) if pending else "暂无"
        return FinalDecision(
            type="final",
            summary=f"因 {reason} 终止",
            answer=(
                f"运行已停止（原因：{reason}）。\n已完成：{completed_text}\n"
                f"未完成：{pending_text}"
            ),
            sources=[],
        )

    def final_after_loop(self, reflection: Reflection | None, observations: list[str]) -> FinalDecision:
        details = "\n".join(f"- {item[:1000]}" for item in observations[-5:]) or "暂无可用观察"
        reason = reflection.next_action if reflection else "检测到重复动作"
        return FinalDecision(
            type="final",
            summary="检测到无进展循环，已停止重复调用",
            answer=f"已停止重复调用。可用结果：\n{details}\n后续建议：{reason}",
            sources=[],
        )

    def final_for_model_error(self, failure: str, observations: list[str]) -> FinalDecision:
        details = "\n".join(f"- {item[:1000]}" for item in observations[-5:]) or "暂无可用观察"
        return FinalDecision(
            type="final",
            summary="模型响应无法解析，运行已停止",
            answer=(
                "模型响应无法解析，运行已停止。\n"
                f"错误摘要：{failure[:500]}\n"
                f"已获得结果：\n{details}"
            ),
            sources=[],
        )

    def final_for_safety_error(self, failure: str, observations: list[str]) -> FinalDecision:
        details = "\n".join(f"- {item[:1000]}" for item in observations[-5:]) or "暂无可用观察"
        return FinalDecision(
            type="final",
            summary="工具调用被安全策略拒绝",
            answer=(
                "工具调用被安全策略拒绝，运行已停止。\n"
                f"原因：{failure[:500]}\n"
                f"已获得结果：\n{details}"
            ),
            sources=[],
        )
