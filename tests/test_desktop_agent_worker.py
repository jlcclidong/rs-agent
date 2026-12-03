"""后台智能体线程与工具失败回传测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QThread  # noqa: E402
from pydantic_ai.models.test import TestModel  # noqa: E402

from rs_agent.desktop.agent_worker import (  # noqa: E402
    AgentWorker,
    conversation_history_to_messages,
)
from rs_agent.desktop.conversations import ConversationMessage  # noqa: E402


def test_agent_worker_is_a_background_qthread() -> None:
    """worker 继承 QThread，模型调用位于线程入口而不是窗口事件处理。"""
    assert issubclass(AgentWorker, QThread)


def test_worker_tool_failure_returns_continuable_reply(
    tmp_path: Path, qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """工具抛 ValueError 时 worker 仍返回可继续的回复，不向界面抛异常。"""
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)

    worker = AgentWorker(
        "计算 NDVI",
        model=TestModel(
            call_tools=["compute_ndvi"],
            custom_output_text="工具失败后仍可继续",
        ),
    )
    completed: list[str] = []
    failed: list[str] = []
    worker.completed.connect(completed.append)
    worker.failed.connect(failed.append)

    worker.start()
    assert worker.wait(10_000)
    qapp.processEvents()  # type: ignore[attr-defined]

    assert completed == ["工具失败后仍可继续"]
    assert failed == []


def test_worker_without_model_reports_failure_without_network(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """没有 MODEL 时 worker 明确失败，不会发起网络请求或让进程崩溃。"""
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    worker = AgentWorker("你好")
    completed: list[str] = []
    failed: list[str] = []
    worker.completed.connect(completed.append)
    worker.failed.connect(failed.append)

    worker.start()
    assert worker.wait(10_000)
    qapp.processEvents()  # type: ignore[attr-defined]

    assert completed == []
    assert failed
    assert "未配置 MODEL" in failed[0]


def test_worker_accepts_injected_runner_without_model(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """测试可注入 agent_factory，不需要 MODEL 或网络即可验证线程信号。"""
    monkeypatch.delenv("MODEL", raising=False)

    class FakeResult:
        output = "注入结果"

    class FakeAgent:
        def run_sync(self, prompt: str, **kwargs: object) -> FakeResult:
            assert "测试请求" in prompt
            return FakeResult()

    worker = AgentWorker("测试请求", agent_factory=lambda _name: FakeAgent())
    completed: list[str] = []
    worker.completed.connect(completed.append)
    worker.start()
    assert worker.wait(10_000)
    qapp.processEvents()  # type: ignore[attr-defined]
    assert completed == ["注入结果"]


def test_conversation_history_is_converted_for_agent() -> None:
    """落盘的纯文本消息可以重建为 Pydantic AI 消息历史。"""
    history = conversation_history_to_messages(
        [
            ConversationMessage(role="user", content="先打开影像", created_at=""),
            ConversationMessage(role="assistant", content="已打开", created_at=""),
        ]
    )

    assert len(history) == 2
    kinds = [message.kind for message in history]
    assert kinds == ["request", "response"]
    assert history[0].parts[0].content == "先打开影像"
    assert history[1].parts[0].content == "已打开"
