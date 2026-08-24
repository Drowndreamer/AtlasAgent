from __future__ import annotations

import pytest

from app.agent.loop_detector import LoopDetector
from app.models.schemas import ToolCall


@pytest.mark.asyncio
async def test_react_run_persists_trace_and_messages(client):
    session_response = await client.post("/api/sessions", json={"title": "测试会话"})
    assert session_response.status_code == 201
    session_id = session_response.json()["id"]

    accepted = await client.post(
        f"/api/sessions/{session_id}/messages",
        json={"message": "计算 2 + 3 * 4", "execution_mode": "react"},
    )
    assert accepted.status_code == 200
    run_id = accepted.json()["run_id"]

    runtime = client._transport.app.state.runtime  # type: ignore[attr-defined]
    await runtime.wait_run(run_id)
    run = (await client.get(f"/api/runs/{run_id}")).json()
    assert run["status"] == "completed"
    assert run["stop_reason"] == "natural"
    events = (await client.get(f"/api/runs/{run_id}/events")).json()
    event_types = [item["event_type"] for item in events]
    assert event_types[0] == "run_started"
    assert "tool_started" in event_types
    assert event_types[-1] == "run_completed"
    delta_events = [item for item in events if item["event_type"] == "assistant_delta"]
    assert len(delta_events) >= 2
    assert delta_events[1]["created_at"] > delta_events[0]["created_at"]
    messages = (await client.get(f"/api/sessions/{session_id}/messages")).json()
    assert any(item["role"] == "assistant" and "14" in item["content"] for item in messages)


@pytest.mark.asyncio
async def test_plan_mode_and_sse(client):
    session_id = (await client.post("/api/sessions", json={})).json()["id"]
    response = await client.post(
        f"/api/sessions/{session_id}/messages",
        json={"message": "比较 SQLite 和 Postgres", "execution_mode": "plan_and_execute", "stream": True},
    )
    assert response.status_code == 200
    assert "event: plan_created" in response.text
    assert "event: run_completed" in response.text
    state = (await client.get(f"/api/sessions/{session_id}/state")).json()
    assert state["checkpoint"]["state"]["execution_mode"] == "plan_and_execute"
    assert state["checkpoint"]["state"]["plan"]


@pytest.mark.asyncio
async def test_context_compaction_keeps_recent_history(client):
    session_id = (await client.post("/api/sessions", json={})).json()["id"]
    runtime = client._transport.app.state.runtime  # type: ignore[attr-defined]
    for index in range(7):
        accepted = await client.post(
            f"/api/sessions/{session_id}/messages",
            json={"message": f"第 {index} 轮任务 " + "约束 " * 250},
        )
        await runtime.wait_run(accepted.json()["run_id"])
    runs = await runtime.repository.list_runs(session_id)
    all_events = []
    for run in runs:
        all_events.extend(await runtime.repository.list_events(run["id"]))
    assert any(event["event_type"] == "context_compacted" for event in all_events)
    state = (await client.get(f"/api/sessions/{session_id}/state")).json()
    assert state["checkpoint"] is not None


def test_loop_detector_repeated_and_ping_pong():
    detector = LoopDetector(max_same_action=3)
    detector.record([ToolCall(name="a", arguments={})], ["one"], "x")
    detector.record([ToolCall(name="a", arguments={})], ["one"], "y")
    detector.record([ToolCall(name="a", arguments={})], ["one"], "z")
    assert detector.is_stuck()
    assert detector.reason() == "same_action_repeated"
