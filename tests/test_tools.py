from __future__ import annotations

import pytest

from app.config import Settings
from app.models.schemas import ToolCall
from app.tools.builtin import build_builtin_tools
from app.tools.registry import ToolRegistry


@pytest.fixture
def registry(tmp_path):
    settings = Settings(project_root=tmp_path)
    registry = ToolRegistry(settings)
    for tool in build_builtin_tools(settings):
        registry.register(tool)
    return registry


@pytest.mark.asyncio
async def test_calculator_is_restricted(registry):
    result = await registry.execute(ToolCall(name="calculator", arguments={"expression": "2 + 3 * 4"}))
    assert result.success
    assert result.content == "14"

    rejected = await registry.execute(ToolCall(name="calculator", arguments={"expression": "__import__('os')"}))
    assert not rejected.success


@pytest.mark.asyncio
async def test_path_safety_and_current_time(registry, tmp_path):
    outside = await registry.execute(
        ToolCall(name="read_local_file", arguments={"path": "../outside.txt"})
    )
    assert not outside.success

    result = await registry.execute(
        ToolCall(name="current_time", arguments={"timezone": "Asia/Shanghai"})
    )
    assert result.success
    assert "+08:00" in result.content


@pytest.mark.asyncio
async def test_unknown_tool_is_structured_error(registry):
    result = await registry.execute(ToolCall(name="not_registered", arguments={}))
    assert not result.success
    assert "Unknown tool" in result.content
