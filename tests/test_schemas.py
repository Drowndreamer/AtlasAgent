from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.agent.gateway import OpenAICompatibleGateway, normalize_openai_message, parse_decision
from app.config import Settings
from app.models.schemas import MessageRequest


def test_execution_mode_is_strict():
    with pytest.raises(ValidationError):
        MessageRequest(message="hello", execution_mode="unknown")


def test_openai_tool_calls_are_normalized_to_atlas_protocol():
    content, calls = normalize_openai_message(
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call-abc",
                    "type": "function",
                    "function": {"name": "calculator", "arguments": '{"expression":"2+2"}'},
                }
            ],
        }
    )
    assert calls[0].call_id == "call-abc"
    decision = parse_decision(content)
    assert decision.type == "tool_call"
    assert decision.tool_calls[0].arguments == {"expression": "2+2"}


def test_reasoning_wrapper_does_not_break_final_json():
    decision = parse_decision('<think>internal reasoning</think> {"type":"final","answer":"ok"}')
    assert decision.type == "final"
    assert decision.answer == "ok"


def test_provider_payload_text_envelope_is_compatible():
    decision = parse_decision(
        '{"type":"final","payload":{"text":"你好！我是 Atlas Agent。"}}'
    )
    assert decision.type == "final"
    assert decision.answer == "你好！我是 Atlas Agent。"


def test_unknown_provider_envelope_with_text_is_compatible():
    decision = parse_decision(
        '{"type":"chat","data":{"content":"你好！有什么可以帮你？"}}'
    )
    assert decision.type == "final"
    assert decision.answer == "你好！有什么可以帮你？"


def test_deepseek_history_does_not_replay_private_reasoning_chain(tmp_path):
    settings = Settings(
        openai_base_url="https://api.deepseek.com",
        openai_api_key="test-key",
        project_root=tmp_path,
    )
    gateway = OpenAICompatibleGateway(settings)
    messages = [
        {"role": "system", "content": "rules"},
        {"role": "assistant", "content": '{"type":"final","answer":"旧回答"}'},
        {"role": "user", "content": "新问题"},
        {
            "role": "assistant",
            "content": "工具摘要",
            "reasoning_content": "opaque continuation",
            "tool_calls": [
                {
                    "id": "call-1",
                    "type": "function",
                    "function": {"name": "calculator", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call-1", "content": "4"},
    ]
    prepared = gateway._prepare_messages(messages)
    assert prepared[1]["role"] == "user"
    assert "旧回答" in prepared[1]["content"]
    assert prepared[3]["role"] == "assistant"
    assert prepared[3]["reasoning_content"] == "opaque continuation"
    assert prepared[4]["role"] == "tool"
