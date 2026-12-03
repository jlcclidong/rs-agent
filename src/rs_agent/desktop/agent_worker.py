"""在后台 QThread 中运行智能体，避免阻塞桌面主线程。

桌面主窗口只负责把用户输入和历史消息交给 :class:`AgentWorker`，并接收
``completed`` / ``failed`` 信号；``run_sync`` 只在 ``run`` 里出现。工具异常仍由
``rs_agent.agent.wrap_tool`` 转成模型可见的 ToolFailed，worker 不修改工具签名。
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from PySide6.QtCore import QThread, Signal

from rs_agent.agent import create_agent, model_available as is_model_available, resolve_model
from rs_agent.desktop.conversations import ConversationMessage

AgentFactory = Callable[[str | None], Any]


def conversation_history_to_messages(
    messages: Iterable[ConversationMessage],
) -> list[Any]:
    """把落盘的纯文本历史转换成 Pydantic AI 的消息历史。

    历史文件只保存用户输入和助手回复的可见文本，不保存工具内部对象；
    需要工具细节时，本轮智能体仍会重新调用已注册工具。
    """
    from pydantic_ai.messages import (
        ModelRequest,
        ModelResponse,
        TextPart,
        UserPromptPart,
    )

    history: list[Any] = []
    for message in messages:
        if message.role == "user":
            history.append(ModelRequest(parts=[UserPromptPart(content=message.content)]))
        elif message.role == "assistant":
            history.append(ModelResponse(parts=[TextPart(content=message.content)]))
    return history


def safe_error_message(exc: BaseException) -> str:
    """生成可展示的失败说明，并抹掉环境中可能出现的密钥值。"""
    message = str(exc).strip() or exc.__class__.__name__
    for name in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GOOGLE_API_KEY",
        "AZURE_OPENAI_API_KEY",
    ):
        value = os.environ.get(name, "")
        if value and value in message:
            message = message.replace(value, "***")
    return message


class AgentWorker(QThread):
    """在独立线程中执行一次智能体回复。"""

    completed = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        prompt: str,
        message_history: Sequence[Any] | None = None,
        *,
        model: Any | None = None,
        model_name: str | None = None,
        history: Sequence[Any] | None = None,
        agent_factory: AgentFactory | None = None,
        parent: Any | None = None,
    ) -> None:
        super().__init__(parent)
        self._prompt = prompt
        chosen_history = message_history if message_history is not None else history
        self._message_history = list(chosen_history or [])
        self._model = model
        self._model_name = model_name
        self._agent_factory = agent_factory or create_agent

    @property
    def prompt(self) -> str:
        """本轮发送给智能体的完整提示（含上下文前缀）。"""
        return self._prompt

    def run(self) -> None:  # noqa: D401 - QThread 入口
        """在线程内构造智能体并同步运行一次，结果通过信号返回。"""
        if self.isInterruptionRequested():
            return
        try:
            if (
                self._model is None
                and self._agent_factory is create_agent
                and not is_model_available(self._model_name)
            ):
                raise RuntimeError(
                    "未配置 MODEL，无法开始对话。请先在环境变量或本机 .env 中设置 MODEL。"
                )
            agent = self._agent_factory(self._model_name)
            result = agent.run_sync(
                self._prompt,
                message_history=self._message_history,
                model=self._model,
            )
            output = result.output
            text = output if isinstance(output, str) else str(output)
            if self.isInterruptionRequested():
                return
            self.completed.emit(text)
        except Exception as exc:  # noqa: BLE001 - 必须把失败稳定地送回界面
            if self.isInterruptionRequested():
                return
            self.failed.emit(safe_error_message(exc))


def current_model_name() -> str | None:
    """返回当前进程环境中的模型标识，不读取或展示密钥。"""
    return resolve_model()
