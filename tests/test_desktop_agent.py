"""桌面层模型可用性与工具错误包装测试。"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest
from pydantic_ai import ToolFailed
from pydantic_ai.messages import ToolReturnPart
from pydantic_ai.models.test import TestModel

from rs_agent.agent import (
    WRAPPED_TOOLS,
    create_agent,
    model_available,
    tool_names,
    wrap_tool,
)
from rs_agent.tools import compute_ndvi


def test_create_agent_without_model_is_not_fatal(monkeypatch: pytest.MonkeyPatch) -> None:
    """没有 MODEL 时仍能构造智能体、列出工具，并明确报告模型不可用。"""
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    agent = create_agent()

    assert agent.model is None
    assert model_available() is False
    assert model_available("test:model") is True
    assert "compute_ndvi" in tool_names(agent)


def test_wrapped_tool_preserves_identity_and_raises_tool_failed() -> None:
    """包装保留原函数名、文档和签名，并把 ValueError 转成 ToolFailed。"""
    wrapped = next(tool for tool in WRAPPED_TOOLS if tool.__name__ == "compute_ndvi")

    assert wrapped.__name__ == compute_ndvi.__name__
    assert wrapped.__doc__ == compute_ndvi.__doc__
    assert inspect.signature(wrapped) == inspect.signature(compute_ndvi)

    with pytest.raises(ToolFailed, match="无法打开栅格"):
        wrapped("/不存在/红光.tif", "/不存在/近红外.tif", "/不存在/输出.tif")


def test_failing_registered_tool_does_not_abort_agent_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """已注册工具抛 ValueError 时，run_sync 返回可继续的失败工具结果。"""
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)

    agent = create_agent()
    assert "compute_ndvi" in tool_names(agent)

    result = agent.run_sync(
        "计算 NDVI",
        model=TestModel(call_tools=["compute_ndvi"], custom_output_text="收到工具失败结果"),
    )

    assert result.output == "收到工具失败结果"
    returns = [
        part
        for message in result.all_messages()
        for part in getattr(message, "parts", [])
        if isinstance(part, ToolReturnPart) and part.tool_name == "compute_ndvi"
    ]
    assert returns, "应记录 compute_ndvi 的工具返回"
    assert returns[0].outcome == "failed"
    assert "无法打开栅格" in str(returns[0].content)


def test_wrap_tool_is_reusable_for_sync_functions() -> None:
    """包装小函数也可直接复用，方便后续桌面层注册自定义工具。"""

    def sample(value: int) -> int:
        """示例工具。"""
        if value < 0:
            raise ValueError("不能为负")
        return value * 2

    wrapped = wrap_tool(sample)
    assert wrapped(3) == 6
    with pytest.raises(ToolFailed, match="不能为负"):
        wrapped(-1)
